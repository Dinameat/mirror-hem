"""Geometry, export and data-handling regressions for MirrorHem 0.1.1.

Based on MirrorHem by Dina Torabi. Licensed under GPL-3.0-or-later.
"""
from __future__ import annotations

import csv
import io
import itertools
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr, redirect_stdout
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

import mirror_hem as mh

DATA = Path(__file__).resolve().parents[1] / "data"


def run_cli(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = mh.main(list(args))
    return code, out.getvalue(), err.getvalue()


def read_rows(stem):
    with (DATA / f"{stem}.csv").open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def half_up(number: Fraction, digits: int = 1) -> float:
    scale = 10 ** digits
    n = (abs(number) * scale + Fraction(1, 2)) // 1
    return (-n if number < 0 else n) / scale


class CorpusTests(unittest.TestCase):
    def test_all_placements_against_independent_rational_arithmetic(self):
        profiles = mh.load_profiles(DATA / "body_profiles.csv")
        garments = mh.load_garments(DATA / "garments.csv")
        frames = mh.load_frames(DATA / "frames.csv")
        placements = inside = off_body = total = 0
        triples = itertools.product(read_rows("body_profiles"), read_rows("garments"), read_rows("frames"))
        for p, g, f in triples:
            key = p["profile_id"], g["garment_id"], f["frame_id"], g["size"]
            with self.subTest(key=key):
                placements += 1
                height = Fraction(p["height_cm"])
                shoulder = height * Fraction(818, 1000)
                floor, top = int(f["floor_y_px"]), int(f["head_top_y_px"])
                scale = (floor - top) / height
                radius = Fraction(p["shoulder_cm"]) * scale / 2
                centre = int(f["center_x_px"])
                left, right = centre - radius, centre + radius
                result = mh.build_edges(profiles, frames, garments, *key)
                svg = ET.fromstring(mh.build_svg(json.loads(json.dumps(result))))
                self.assertEqual(result["line_x_px"], {"left": half_up(left), "right": half_up(right)})
                self.assertEqual(result["px_per_cm"], half_up(scale, 2))
                actual = {e["edge"]: e for e in result["edges"]}
                for kind, field, start in (
                    ("hem", "length_cm", shoulder),
                    ("cuff", "sleeve_cm", shoulder),
                    ("leg", "inseam_cm", Fraction(p["inseam_cm"])),
                ):
                    if not g[field]:
                        self.assertNotIn(kind, actual)
                        continue
                    total += 1
                    edge = actual.pop(kind)
                    altitude = start - Fraction(g[field])
                    y = floor - altitude * scale
                    sides = [
                        name for name, clipped in (
                            ("top", y < 0), ("bottom", y > int(f["height_px"])),
                            ("left", left < 0), ("right", right > int(f["width_px"])),
                        ) if clipped
                    ]
                    inside += not sides
                    off_body += not 0 <= altitude <= height
                    self.assertEqual(edge["on_body"], 0 <= altitude <= height)
                    self.assertEqual(edge["inside"], not sides)
                    self.assertEqual(edge["clipped"], sides)
                    self.assertEqual(edge["height_from_floor_cm"], half_up(altitude))
                    self.assertEqual(edge["screen_y"], half_up(1 - altitude / height, 4))
                    self.assertEqual(edge["y_px"], half_up(y))
                    if kind == "cuff":
                        self.assertEqual(edge["vs_wrist_cm"], half_up(Fraction(p["arm_cm"]) - Fraction(g[field])))
                    line = svg.find(f".//*[@id='edge-{kind}']")
                    for attr, value in (("x1", left), ("x2", right), ("y1", y), ("y2", y)):
                        self.assertEqual(float(line.get(attr)), half_up(value))
                self.assertFalse(actual)
        self.assertEqual((placements, total, inside, off_body), (480, 720, 579, 42))


class RegressionTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.profile = self.root / "body_profiles.csv"
        self.frame = self.root / "frames.csv"
        self.garment = self.root / "garments.csv"
        self.write(self.profile, mh.PROFILE_COLUMNS, "P,A,168,39.04,58,78")
        self.write(self.frame, mh.FRAME_COLUMNS, "F,Full,1080,1920,100,1780,195")
        self.write(self.garment, mh.GARMENT_COLUMNS, "G,Shirt,shirt,L,72,61,")
        self.options = ("--profiles", str(self.profile), "--frames", str(self.frame),
                        "--garments", str(self.garment))

    @staticmethod
    def write(path, columns, data):
        path.write_text(",".join(columns) + "\n" + data + "\n", encoding="utf-8")

    def get_svg(self):
        code, out, err = run_cli(*self.options, "svg", "P", "G", "F", "--json")
        self.assertEqual((code, err), (0, ""))
        result = json.loads(out)
        return result, ET.fromstring(result["svg"])

    def test_fractional_width_survives_json_roundtrip(self):
        result, svg = self.get_svg()
        self.assertEqual(result["line_x_px"], {"left": -0.2, "right": 390.2})
        self.assertEqual(result["edges"][0]["clipped"], ["left"])
        self.assertEqual(svg.find(".//*[@id='edge-hem']").get("x1"), "-0.2")
        self.assertEqual(mh.build_svg(result), result["svg"])

    def test_exact_bottom_with_repeating_quotient(self):
        self.write(self.profile, mh.PROFILE_COLUMNS, "P,A,153,36,52,76")
        self.write(self.frame, mh.FRAME_COLUMNS, "F,Border,1080,980,0,1020,540")
        self.write(self.garment, mh.GARMENT_COLUMNS, "G,Pants,trousers,S,,,70")
        result, _ = self.get_svg()
        self.assertEqual(result["edges"][0]["y_px"], 980)
        self.assertTrue(result["edges"][0]["inside"])

    def test_exact_top_with_cropped_head(self):
        self.write(self.profile, mh.PROFILE_COLUMNS, "P,A,153,36,52,76")
        self.write(self.frame, mh.FRAME_COLUMNS, "F,Crop,1080,980,-620,400,540")
        self.write(self.garment, mh.GARMENT_COLUMNS, "G,Pants,trousers,S,,,16")
        result, _ = self.get_svg()
        self.assertEqual(result["edges"][0]["y_px"], 0)
        self.assertTrue(result["edges"][0]["inside"])

    def test_submillimetre_height_does_not_divide_by_display_zero(self):
        self.write(self.profile, mh.PROFILE_COLUMNS, "P,A,0.04,0.01,0.01,0.01")
        result, _ = self.get_svg()
        self.assertEqual(result["line_x_px"], {"left": -15.0, "right": 405.0})

    def test_old_payload_with_ordinary_dimensions_still_renders(self):
        result, _ = self.get_svg()
        del result["line_x_px"]
        ET.fromstring(mh.build_svg(result))

    def test_submillimetre_floor_gap_is_not_described_as_zero_below(self):
        self.write(self.garment, mh.GARMENT_COLUMNS, "G,Pants,trousers,S,,,78.01")
        result, _ = self.get_svg()
        self.assertEqual(result["edges"][0]["where"], "<0.1 cm below the floor")
        self.assertFalse(result["edges"][0]["on_body"])

    def test_close_captions_keep_distinct_baselines(self):
        self.write(self.garment, mh.GARMENT_COLUMNS, "G,Shirt,shirt,L,60,60,")
        _, svg = self.get_svg()
        labels = list(svg.find(".//*[@id='labels']"))
        self.assertGreater(abs(float(labels[1].get("y")) - float(labels[0].get("y"))),
                           float(labels[0].get("font-size")))

    def test_narrow_frame_centres_labels(self):
        self.write(self.frame, mh.FRAME_COLUMNS, "F,Narrow,180,360,0,360,90")
        _, svg = self.get_svg()
        label = svg.find(".//*[@id='label-hem']")
        self.assertEqual(label.get("text-anchor"), "middle")
        self.assertEqual(float(label.get("x")), 90)

    def test_below_frame_label_is_readable_without_moving_geometry(self):
        self.write(self.frame, mh.FRAME_COLUMNS, "F,Crop,1080,500,100,1780,540")
        _, svg = self.get_svg()
        label = svg.find(".//*[@id='label-hem']")
        self.assertTrue(label.text.startswith("Below frame"))
        self.assertLess(float(label.get("y")), 500)
        self.assertGreater(float(svg.find(".//*[@id='edge-hem']").get("y1")), 500)

    def test_right_leaning_frame_moves_text_to_left(self):
        self.write(self.frame, mh.FRAME_COLUMNS, "F,Right,1080,1920,100,1780,950")
        _, svg = self.get_svg()
        self.assertEqual(svg.find(".//*[@id='label-hem']").get("text-anchor"), "end")

    def test_reject_xml_control_character(self):
        self.write(self.profile, mh.PROFILE_COLUMNS, "P,An\x01n,168,39,58,78")
        code, out, err = run_cli(*self.options, "svg", "P", "G", "F")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("invalid XML character in profile_name", err)

    def test_very_long_mantissa_has_controlled_error(self):
        self.write(self.profile, mh.PROFILE_COLUMNS, "P,A,168." + "3" * 100 + ",39,58,78")
        code, out, err = run_cli(*self.options, "summary")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("invalid height_cm", err)

    def test_row_number_after_blank_lines_and_extra_header(self):
        self.write(self.profile, (*mh.PROFILE_COLUMNS, "extra"), "\nP,A,168,39,58,78")
        code, out, err = run_cli(*self.options, "profiles")
        self.assertEqual((code, out), (2, ""))
        self.assertIn(":3: malformed row (expected 7 columns", err)

    def test_list_reads_only_the_requested_input(self):
        for command, path in (("profiles", self.profile), ("frames", self.frame), ("garments", self.garment)):
            with self.subTest(command=command):
                args = [arg if not arg.endswith(".csv") or arg == str(path) else "missing.csv" for arg in self.options]
                code, out, err = run_cli(*args, command, "--json")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(len(json.loads(out)[command]), 1)

    def test_protect_all_input_files(self):
        for path in (self.profile, self.frame, self.garment):
            before = path.read_bytes()
            code, out, err = run_cli(*self.options, "svg", "P", "G", "F", "--out", str(path))
            self.assertEqual((code, out), (2, ""))
            self.assertIn("overwrite an input", err)
            self.assertEqual(path.read_bytes(), before)

    def test_input_alias_cannot_be_overwritten(self):
        alias = self.root / "alias.svg"
        try:
            os.link(self.garment, alias)
        except OSError as exc:
            self.skipTest(str(exc))
        before = self.garment.read_bytes()
        code, out, err = run_cli(*self.options, "svg", "P", "G", "F", "--out", str(alias))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("overwrite an input", err)
        self.assertEqual(alias.read_bytes(), before)

    def test_existing_unrelated_text_is_preserved(self):
        target = self.root / "notes.txt"
        target.write_text("notes", encoding="utf-8")
        code, out, _ = run_cli(*self.options, "svg", "P", "G", "F", "--out", str(target))
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(target.read_text(encoding="utf-8"), "notes")

    def test_failed_replace_leaves_no_temporary_output(self):
        target = self.root / "out.svg"
        target.write_text("old", encoding="utf-8")
        before = set(self.root.iterdir())
        with patch.object(Path, "replace", side_effect=OSError("test failure")):
            code, out, err = run_cli(*self.options, "svg", "P", "G", "F", "--out", str(target))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("cannot write file", err)
        self.assertEqual(target.read_text(encoding="utf-8"), "old")
        self.assertEqual(set(self.root.iterdir()), before)

    def test_packaged_data_fallback_and_local_override(self):
        package = self.root / "mirror_hem_data"
        package.mkdir()
        (package / "garments.csv").touch()
        with patch.dict(os.environ, {"MIRROR_HEM_DATA_DIR": ""}):
            self.assertEqual(mh.default_data_dir(self.root, self.root), package)
            local = self.root / "data"
            local.mkdir()
            (local / "garments.csv").touch()
            self.assertEqual(mh.default_data_dir(self.root, self.root), local)


if __name__ == "__main__":
    unittest.main()
