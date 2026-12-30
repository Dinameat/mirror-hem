# Author: Dina Torabi (https://github.com/Dinameat)
# Copyright (c) 2026 Dina Torabi. Licensed under GPL-3.0-or-later (see LICENSE).
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from decimal import Decimal
from pathlib import Path
import mirror_hem as mh
PROFILE_HEADER = "profile_id,profile_name,height_cm,shoulder_cm,arm_cm,inseam_cm"
FRAME_HEADER = "frame_id,frame_name,width_px,height_px,head_top_y_px,floor_y_px,center_x_px"
GARMENT_HEADER = "garment_id,garment_name,garment_type,size,length_cm,sleeve_cm,inseam_cm"
REPO = Path(__file__).resolve().parents[1]
NS = "{http://www.w3.org/2000/svg}"
def _write(path: Path, header: str, rows: list[str], *, encoding: str = "utf-8", newline: str = "\n") -> None:
    lines = ([header] if header else []) + rows
    path.write_text(newline.join(lines) + newline, encoding=encoding)
def _run(argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = mh.main(argv)
    return code, stdout.getvalue(), stderr.getvalue()
@contextmanager
def _env(name: str, value: str | None):
    """Temporarily set (or remove) an environment variable."""
    previous = os.environ.get(name)
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = previous
def _svg_line(document: str, name: str) -> ET.Element:
    root = ET.fromstring(document)
    for line in root.find(f"{NS}g[@id='edges']"):
        if line.get("id") == f"edge-{name}":
            return line
    raise AssertionError(f"no line for {name}")
def _svg_text(document: str, name: str) -> str:
    root = ET.fromstring(document)
    for node in root.find(f"{NS}g[@id='labels']"):
        if node.get("id") == f"label-{name}":
            return node.text or ""
    raise AssertionError(f"no label for {name}")
class MirrorHemTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.profiles_path = self.dir / "body_profiles.csv"
        self.frames_path = self.dir / "frames.csv"
        self.garments_path = self.dir / "garments.csv"
        self._write_profiles(
            [
                "P1,Ann,170,38,60,75",
                "P2,Bea,160,36,55,70",
            ]
        )
        self._write_frames(
            [
                "F1,full 1000,1000,1000,100,900,500",
                "F2,off centre,1000,1000,100,900,60",
            ]
        )
        self._write_garments(
            [
                "X1,test shirt,shirt,S,60,55,",
                "X1,test shirt,shirt,M,64,56,",
                "X2,test trousers,trousers,S,,,70",
                "X3,test dress,dress,S,100,,",
            ]
        )
    def tearDown(self) -> None:
        self.tmp.cleanup()
    # ------------------------------------------------------------------ #
    # Fixtures and helpers
    # ------------------------------------------------------------------ #
    def _write_profiles(self, rows: list[str], *, header: str = PROFILE_HEADER, **kw) -> None:
        _write(self.profiles_path, header, rows, **kw)
    def _write_frames(self, rows: list[str], *, header: str = FRAME_HEADER, **kw) -> None:
        _write(self.frames_path, header, rows, **kw)
    def _write_garments(self, rows: list[str], *, header: str = GARMENT_HEADER, **kw) -> None:
        _write(self.garments_path, header, rows, **kw)
    def _args(self, *extra: str, profiles=None, frames=None, garments=None) -> list[str]:
        return [
            "--profiles",
            str(profiles if profiles is not None else self.profiles_path),
            "--frames",
            str(frames if frames is not None else self.frames_path),
            "--garments",
            str(garments if garments is not None else self.garments_path),
            *extra,
        ]
    def _ok(self, *extra: str, **kw) -> str:
        code, out, err = _run(self._args(*extra, **kw))
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        return out
    def _ok_default(self, *extra: str) -> str:
        code, out, err = _run(list(extra))
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        return out
    def _ok_json(self, *extra: str, **kw):
        return json.loads(self._ok(*extra, "--json", **kw))
    def _ok_default_json(self, *extra: str):
        return json.loads(self._ok_default(*extra, "--json"))
    def _assert_data_error(self, argv: list[str], contains: str | None = None) -> str:
        code, out, err = _run(argv)
        self.assertEqual(code, 2, f"expected exit 2, got {code}; stderr={err!r}")
        self.assertEqual(out, "")
        self.assertTrue(err.startswith("Error: "), err)
        self.assertTrue(err.endswith("\n"), err)
        if contains is not None:
            self.assertIn(contains, err)
        return err
    def _assert_profiles_error(self, rows: list[str], contains: str, **kw) -> None:
        self._write_profiles(rows, **kw)
        self._assert_data_error(self._args("profiles"), contains)
    def _assert_frames_error(self, rows: list[str], contains: str, **kw) -> None:
        self._write_frames(rows, **kw)
        self._assert_data_error(self._args("frames"), contains)
    def _assert_garments_error(self, rows: list[str], contains: str, **kw) -> None:
        self._write_garments(rows, **kw)
        self._assert_data_error(self._args("garments"), contains)
    # ------------------------------------------------------------------ #
    # Shipped synthetic data
    # ------------------------------------------------------------------ #
    def test_shipped_summary_text(self) -> None:
        out = self._ok_default("summary")
        self.assertEqual(
            out,
            "Placements: 480 (4 profiles × 20 garment sizes × 6 frames) | Edges: 720 | "
            "Inside frame: 579 (80.4%) | Clipped: 141\n"
            "Edges falling off the body: 42\n"
            "  hem   edges 360: clipped 60, off the body 0\n"
            "  cuff  edges 240: clipped 40, off the body 0\n"
            "  leg   edges 120: clipped 41, off the body 42\n"
            "Tightest frame: FR_04 (off-centre 1200x1600) — 0 of 120 edges inside\n",
        )
    def test_shipped_summary_json_totals_add_up(self) -> None:
        payload = self._ok_default_json("summary")
        self.assertEqual(payload["placements"], 480)
        self.assertEqual(payload["profiles"], 4)
        self.assertEqual(payload["frames"], 6)
        self.assertEqual(payload["garment_sizes"], 20)
        edges = sum(counts["total"] for counts in payload["per_edge"].values())
        self.assertEqual(edges, payload["edges"])
        self.assertEqual(edges, 720)
        clipped = sum(counts["clipped"] for counts in payload["per_edge"].values())
        self.assertEqual(clipped, payload["clipped"])
        self.assertEqual(payload["inside"] + payload["clipped"], payload["edges"])
        self.assertEqual(payload["inside"], 579)
        self.assertEqual(payload["inside_pct"], 80.4)
        self.assertEqual(payload["off_body"], 42)
        self.assertEqual(
            payload["per_edge"],
            {
                "hem": {"total": 360, "clipped": 60, "off_body": 0},
                "cuff": {"total": 240, "clipped": 40, "off_body": 0},
                "leg": {"total": 120, "clipped": 41, "off_body": 42},
            },
        )
        self.assertEqual(payload["tightest_frame"]["frame_id"], "FR_04")
        self.assertEqual(payload["tightest_frame"]["inside"], 0)
        self.assertEqual(payload["tightest_frame"]["edges"], 120)
        by_frame = {f["frame_id"]: f["inside"] for f in payload["per_frame"]}
        self.assertEqual(
            by_frame,
            {"FR_01": 120, "FR_02": 120, "FR_03": 120, "FR_04": 0, "FR_05": 119, "FR_06": 100},
        )
        self.assertEqual(len(payload["per_frame"]), 6)
        self.assertEqual(sum(f["inside"] for f in payload["per_frame"]), payload["inside"])
        self.assertEqual(sum(f["edges"] for f in payload["per_frame"]), payload["edges"])
    def test_shipped_profiles_text(self) -> None:
        out = self._ok_default("profiles")
        self.assertEqual(
            out,
            "BP_01 Ava: height=168 cm, shoulder=39, arm=58, inseam=78\n"
            "BP_02 Mina: height=160 cm, shoulder=36, arm=55, inseam=73\n"
            "BP_03 Sara: height=175 cm, shoulder=42, arm=61, inseam=82\n"
            "BP_04 Nora: height=164 cm, shoulder=38, arm=57, inseam=76\n",
        )
    def test_shipped_profiles_json(self) -> None:
        payload = self._ok_default_json("profiles")
        self.assertEqual(len(payload["profiles"]), 4)
        self.assertEqual(
            payload["profiles"][0],
            {
                "profile_id": "BP_01",
                "profile_name": "Ava",
                "height_cm": 168.0,
                "shoulder_cm": 39.0,
                "arm_cm": 58.0,
                "inseam_cm": 78.0,
            },
        )
    def test_shipped_frames_text(self) -> None:
        out = self._ok_default("frames")
        self.assertEqual(
            out,
            "FR_01 portrait 1080x1920: 1080×1920 px, body span 1540 px\n"
            "FR_02 square 1000x1000: 1000×1000 px, body span 900 px\n"
            "FR_03 landscape 1600x900: 1600×900 px, body span 750 px\n"
            "FR_04 off-centre 1200x1600: 1200×1600 px, body span 1350 px\n"
            "FR_05 cropped head 1080x1350: 1080×1350 px, body span 1410 px\n"
            "FR_06 cropped feet 1080x1350: 1080×1350 px, body span 1410 px\n",
        )
    def test_shipped_frames_json(self) -> None:
        payload = self._ok_default_json("frames")
        self.assertEqual(len(payload["frames"]), 6)
        self.assertEqual(
            payload["frames"][3],
            {
                "frame_id": "FR_04",
                "frame_name": "off-centre 1200x1600",
                "width_px": 1200,
                "height_px": 1600,
                "head_top_y_px": 150,
                "floor_y_px": 1500,
                "center_x_px": 60,
                "body_span_px": 1350,
            },
        )
    def test_shipped_garments_text_and_json(self) -> None:
        out = self._ok_default("garments")
        lines = out.splitlines()
        self.assertEqual(len(lines), 20)
        self.assertEqual(lines[0], "G01 linen shirt [shirt] XS: length 68 cm, sleeve 59 cm")
        self.assertEqual(lines[10], "G03 wrap dress [dress] XS: length 98 cm")
        self.assertEqual(lines[15], "G04 wide-leg trousers [trousers] XS: inseam 72 cm")
        payload = self._ok_default_json("garments")
        self.assertEqual(
            payload["garments"][0],
            {
                "garment_id": "G01",
                "garment_name": "linen shirt",
                "garment_type": "shirt",
                "size": "XS",
                "length_cm": 68.0,
                "sleeve_cm": 59.0,
                "inseam_cm": None,
            },
        )
        self.assertEqual(payload["garments"][15]["length_cm"], None)
        self.assertEqual(payload["garments"][15]["inseam_cm"], 72.0)
    def test_shipped_edges_ava_linen_shirt_m_text(self) -> None:
        out = self._ok_default("edges", "Ava", "G01", "FR_01", "--size", "M")
        self.assertEqual(
            out,
            "Ava (BP_01) wearing linen shirt (G01) size M on portrait 1080x1920 (FR_01) — 9.17 px/cm\n"
            "  hem                65.4 cm from the floor  (72 cm from shoulder line)  screen_y 0.6106  y   1120.3 px  inside\n"
            "      17.5 cm above knee level\n"
            "  sleeve cuff        76.4 cm from the floor  (61 cm from shoulder line)  screen_y 0.5451  y   1019.4 px  inside\n"
            "      3 cm below wrist level\n",
        )
    def test_shipped_edges_ava_linen_shirt_m_json(self) -> None:
        payload = self._ok_default_json("edges", "BP_01", "G01", "FR_01", "--size", "M")
        self.assertEqual(payload["px_per_cm"], 9.17)
        self.assertEqual(payload["garment"]["size"], "M")
        hem, cuff = payload["edges"]
        self.assertEqual(
            hem,
            {
                "edge": "hem",
                "label": "hem",
                "measurement_cm": 72.0,
                "reference": "shoulder line",
                "height_from_floor_cm": 65.4,
                "where": "17.5 cm above knee level",
                "between": ["knee", "hip"],
                "on_body": True,
                "screen_y": 0.6106,
                "y_px": 1120.3,
                "inside": True,
                "clipped": [],
            },
        )
        self.assertEqual(
            cuff,
            {
                "edge": "cuff",
                "label": "sleeve cuff",
                "measurement_cm": 61.0,
                "reference": "shoulder line",
                "height_from_floor_cm": 76.4,
                "where": "3 cm below wrist level",
                "between": None,
                "on_body": True,
                "screen_y": 0.5451,
                "y_px": 1019.4,
                "inside": True,
                "clipped": [],
                "vs_wrist_cm": -3.0,
            },
        )
    def test_default_size_is_the_middle_listed_size(self) -> None:
        # G01 lists XS, S, M, L, XL -> M; G03 lists XS..XL -> M; G04 lists XS..XL -> M
        payload = self._ok_default_json("edges", "Ava", "G01", "FR_01")
        self.assertEqual(payload["garment"]["size"], "M")
        payload = self._ok_default_json("edges", "Ava", "G03", "FR_01")
        self.assertEqual(payload["garment"]["size"], "M")
        payload = self._ok_default_json("edges", "Ava", "G04", "FR_01")
        self.assertEqual(payload["garment"]["size"], "M")
    def test_size_lookup_ignores_case_and_spaces(self) -> None:
        payload = self._ok_default_json("edges", "Ava", "G01", "FR_01", "--size", "  m ")
        self.assertEqual(payload["garment"]["size"], "M")
    def test_dress_hem_above_ankle(self) -> None:
        payload = self._ok_default_json("edges", "Mina", "G03", "FR_04", "--size", "L")
        hem = payload["edges"][0]
        self.assertEqual(hem["height_from_floor_cm"], 23.9)
        self.assertEqual(hem["where"], "17.6 cm above ankle level")
        self.assertEqual(hem["between"], ["ankle", "knee"])
        self.assertEqual(hem["y_px"], 1298.5)
        self.assertEqual(payload["px_per_cm"], 8.44)
    def test_trousers_leg_below_the_floor(self) -> None:
        payload = self._ok_default_json("edges", "Nora", "G04", "FR_06", "--size", "XL")
        leg = payload["edges"][0]
        self.assertEqual(leg["edge"], "leg")
        self.assertEqual(leg["label"], "trouser leg hem")
        self.assertEqual(leg["height_from_floor_cm"], -4.0)
        self.assertEqual(leg["where"], "4 cm below the floor")
        self.assertFalse(leg["on_body"])
        self.assertIsNone(leg["between"])
        self.assertEqual(leg["screen_y"], 1.0244)
        self.assertEqual(leg["y_px"], 1484.4)
        self.assertFalse(leg["inside"])
        self.assertEqual(leg["clipped"], ["bottom"])
        text = self._ok_default("edges", "Nora", "G04", "FR_06", "--size", "XL")
        self.assertIn("4 cm below the floor", text)
        self.assertIn("clipped bottom", text)
    def test_trousers_leg_near_ankle(self) -> None:
        payload = self._ok_default_json("edges", "Sara", "G04", "FR_03", "--size", "XS")
        leg = payload["edges"][0]
        self.assertEqual(leg["height_from_floor_cm"], 10.0)
        self.assertEqual(leg["where"], "3.2 cm above ankle level")
        self.assertEqual(leg["between"], ["ankle", "knee"])
        self.assertTrue(leg["inside"])
    def test_jacket_on_cropped_head_frame(self) -> None:
        payload = self._ok_default_json("edges", "Sara", "G02", "FR_05", "--size", "L")
        hem, cuff = payload["edges"]
        self.assertEqual(hem["height_from_floor_cm"], 71.2)
        self.assertEqual(hem["where"], "21.3 cm above knee level")
        self.assertEqual(hem["y_px"], 716.7)
        self.assertTrue(hem["inside"])
        self.assertEqual(cuff["vs_wrist_cm"], -2.0)
        self.assertEqual(cuff["where"], "2 cm below wrist level")
    def test_lookup_by_name_case_and_spaces(self) -> None:
        by_id = self._ok_default_json("edges", "bp_01", "G01", "fr_01", "--size", "M")
        by_name = self._ok_default_json("edges", "  ava ", "  linen shirt ", " portrait 1080x1920 ", "--size", "m")
        self.assertEqual(by_id, by_name)
    def test_lookup_by_garment_name_trousers(self) -> None:
        payload = self._ok_default_json("edges", "Ava", "wide-leg trousers", "FR_01")
        self.assertEqual(payload["garment"]["garment_id"], "G04")
        self.assertEqual(payload["garment"]["size"], "M")
    # ------------------------------------------------------------------ #
    # Hand-computed placement
    # ------------------------------------------------------------------ #
    def test_hand_computed_hem_and_cuff(self) -> None:
        # Ann: height 170 -> shoulder 170 * 0.818 = 139.06; wrist 139.06 - 60 = 79.06
        payload = self._ok_json("edges", "P1", "X1", "F1", "--size", "S")
        hem, cuff = payload["edges"]
        # length 60 -> hem 139.06 - 60 = 79.06
        self.assertEqual(hem["height_from_floor_cm"], 79.1)
        self.assertEqual(hem["measurement_cm"], 60.0)
        self.assertEqual(hem["reference"], "shoulder line")
        self.assertEqual(hem["between"], ["knee", "hip"])
        self.assertEqual(hem["where"], "11 cm below hip level")
        self.assertTrue(hem["on_body"])
        self.assertEqual(hem["screen_y"], 0.5349)
        self.assertEqual(hem["y_px"], 528.0)
        # sleeve 55 -> cuff 139.06 - 55 = 84.06, wrist 79.06 -> 5 cm above wrist level
        self.assertEqual(cuff["height_from_floor_cm"], 84.1)
        self.assertEqual(cuff["where"], "5 cm above wrist level")
        self.assertEqual(cuff["vs_wrist_cm"], 5.0)
        self.assertEqual(cuff["screen_y"], 0.5055)
        self.assertEqual(cuff["y_px"], 504.4)
        self.assertIsNone(cuff["between"])
        self.assertEqual(payload["px_per_cm"], 4.71)
    def test_hand_computed_trouser_leg(self) -> None:
        # Ann inseam 75, trouser inseam 70 -> hem 5 cm above the floor
        payload = self._ok_json("edges", "P1", "X2", "F1")
        leg = payload["edges"][0]
        self.assertEqual(leg["edge"], "leg")
        self.assertEqual(leg["measurement_cm"], 70.0)
        self.assertEqual(leg["reference"], "crotch")
        self.assertEqual(leg["height_from_floor_cm"], 5.0)
        self.assertEqual(leg["where"], "1.6 cm below ankle level")
        self.assertEqual(leg["between"], ["floor", "ankle"])
        self.assertTrue(leg["on_body"])
        self.assertEqual(leg["screen_y"], 0.9706)
        self.assertEqual(leg["y_px"], 876.5)
    def test_hand_computed_leg_at_the_floor(self) -> None:
        # Bea inseam 70, trouser inseam 70 -> hem exactly at the floor
        payload = self._ok_json("edges", "P2", "X2", "F1")
        leg = payload["edges"][0]
        self.assertEqual(leg["height_from_floor_cm"], 0.0)
        self.assertEqual(leg["where"], "at the floor")
        self.assertEqual(leg["between"], ["floor", "ankle"])
        self.assertTrue(leg["on_body"])
        self.assertTrue(leg["inside"])
    def test_dress_longer_than_the_body_goes_below_the_floor(self) -> None:
        # Ann shoulder 139.06, dress length 100 -> hem 39.06 (fine); use a longer dress
        self._write_garments(["X4,long dress,dress,S,150,,"])
        payload = self._ok_json("edges", "P1", "X4", "F1")
        hem = payload["edges"][0]
        self.assertEqual(hem["height_from_floor_cm"], -10.9)
        self.assertEqual(hem["where"], "10.9 cm below the floor")
        self.assertFalse(hem["on_body"])
        self.assertIsNone(hem["between"])
    def test_short_shirt_hem_above_hip_and_near_bust(self) -> None:
        # Ann bust 170 * 0.72 = 122.4; length 17 -> hem 122.06 (0.34 below bust level)
        self._write_garments(["X5,cropped top,shirt,S,17,,"])
        payload = self._ok_json("edges", "P1", "X5", "F1")
        hem = payload["edges"][0]
        self.assertEqual(hem["height_from_floor_cm"], 122.1)
        self.assertEqual(hem["where"], "at bust level")
        self.assertEqual(hem["between"], ["waist", "bust"])
    def test_near_tolerance_boundary_is_exact_decimal(self) -> None:
        # Ann hip = 90.1; hem 88.6 is exactly 1.5 cm below -> "at hip level"; 88.59 is 1.51 below
        self._write_garments(
            [
                "X6,edge dress,dress,S,50.46,,",
                "X6,edge dress,dress,M,50.47,,",
            ]
        )
        # 139.06 - 50.46 = 88.60 (exactly 1.5 below hip); 139.06 - 50.47 = 88.59 (1.51 below)
        at_hip = self._ok_json("edges", "P1", "X6", "F1", "--size", "S")["edges"][0]
        self.assertEqual(at_hip["height_from_floor_cm"], 88.6)
        self.assertEqual(at_hip["where"], "at hip level")
        below = self._ok_json("edges", "P1", "X6", "F1", "--size", "M")["edges"][0]
        self.assertEqual(below["height_from_floor_cm"], 88.6)
        self.assertEqual(below["where"], "1.5 cm below hip level")
    def test_cuff_above_and_below_wrist(self) -> None:
        # Ann wrist 79.06. sleeve 60 -> cuff 79.06 exactly at wrist; sleeve 58.06 -> 1 cm above; 62 -> 2.94 below
        self._write_garments(
            [
                "X7,sleeve test,shirt,S,60,60,",
                "X7,sleeve test,shirt,M,60,58,",
                "X7,sleeve test,shirt,L,60,62,",
            ]
        )
        at_wrist = self._ok_json("edges", "P1", "X7", "F1", "--size", "S")["edges"][1]
        self.assertEqual(at_wrist["where"], "at wrist level")
        self.assertEqual(at_wrist["vs_wrist_cm"], 0.0)
        above = self._ok_json("edges", "P1", "X7", "F1", "--size", "M")["edges"][1]
        self.assertEqual(above["where"], "2 cm above wrist level")
        self.assertEqual(above["vs_wrist_cm"], 2.0)
        below = self._ok_json("edges", "P1", "X7", "F1", "--size", "L")["edges"][1]
        self.assertEqual(below["where"], "2 cm below wrist level")
        self.assertEqual(below["vs_wrist_cm"], -2.0)
    def test_very_short_garment_hem_near_shoulder(self) -> None:
        # a garment with length 1 cm puts the hem at 139.06 - 1 = 138.06 cm on Ann (shoulder 139.06)
        self._write_garments(["X8,tiny top,shirt,S,1,,"])
        payload = self._ok_json("edges", "P1", "X8", "F1")
        hem = payload["edges"][0]
        self.assertEqual(hem["height_from_floor_cm"], 138.1)
        self.assertEqual(hem["where"], "at shoulder level")
        self.assertTrue(hem["on_body"])
        self.assertEqual(hem["between"], ["bust", "shoulder"])
    def test_px_per_cm_scales_with_frame_span(self) -> None:
        short = self._ok_json("edges", "P1", "X1", "F1", "--size", "S")
        self._write_frames(["F9,short,1000,500,100,300,500"])
        tall = self._ok_json("edges", "P1", "X1", "F9", "--size", "S")
        self.assertEqual(short["px_per_cm"], 4.71)
        self.assertEqual(tall["px_per_cm"], 1.18)
        self.assertEqual(tall["edges"][0]["y_px"], 207.0)
    # ------------------------------------------------------------------ #
    # Rounding and helpers
    # ------------------------------------------------------------------ #
    def test_round_half_up_helper(self) -> None:
        self.assertEqual(mh._out(Decimal("2.25"), 1), 2.3)
        self.assertEqual(mh._out(Decimal("2.35"), 1), 2.4)
        self.assertEqual(mh._out(Decimal("-2.25"), 1), -2.3)
        self.assertEqual(mh._out(Decimal("0.125"), 2), 0.13)
        self.assertEqual(mh._out(Decimal("0.00005"), 4), 0.0001)
        self.assertEqual(mh._fixed(Decimal("460.25"), 1), "460.3")
        self.assertEqual(mh._fixed(Decimal("180"), 1), "180.0")
        self.assertEqual(mh._num(Decimal("32.0")), "32")
        self.assertEqual(mh._num(Decimal("32.50")), "32.5")
    def test_svg_helpers_round_half_up(self) -> None:
        self.assertEqual(mh._svg_coord(Decimal("2.25")), "2.3")
        self.assertEqual(mh._svg_coord(0.15), "0.2")
        self.assertEqual(mh._svg_coord(460.25), "460.3")
        self.assertEqual(mh._svg_coord(180), "180.0")
        self.assertEqual(mh._svg_coord(-0.04), "0.0")
        self.assertEqual(mh._svg_coord(-0.0), "0.0")
        self.assertEqual(mh._svg_label(Decimal("137.424")), "137.4")
        self.assertEqual(mh._svg_label(168.0), "168")
        self.assertEqual(mh._svg_label(79.06), "79.1")
        with self.assertRaises(TypeError):
            mh._svg_coord(True)
        with self.assertRaises(TypeError):
            mh._svg_label(False)
    def test_negative_zero_never_shown(self) -> None:
        self.assertEqual(mh._out(Decimal("-0.04"), 1), 0.0)
        self.assertEqual(str(mh._out(Decimal("-0.04"), 1)), "0.0")
        self.assertEqual(mh._fixed(Decimal("-0.0"), 1), "0.0")
    def test_wide_context_handles_very_precise_values(self) -> None:
        self.assertEqual(mh._out(Decimal("123456789012345678901234567890.125"), 2), 123456789012345678901234567890.13)
    def test_edge_counts_as_inside(self) -> None:
        # Frame F3: head top 100, floor 900; Ann height 170. Put the hem exactly at the bottom edge y = 1000.
        # screen_y = 1 - h/170; y = 100 + screen_y * 800 = 1000 -> screen_y = 1.125 -> h = -21.25
        self._write_frames(["F3,edge,1000,1000,100,900,500"])
        # shoulder 139.06 - length 160.31 = -21.25
        self._write_garments(["X9,floor test,dress,S,160.31,,"])
        payload = self._ok_json("edges", "P1", "X9", "F3")
        hem = payload["edges"][0]
        self.assertEqual(hem["height_from_floor_cm"], -21.3)
        self.assertEqual(hem["y_px"], 1000.0)
        self.assertTrue(hem["inside"])
        self.assertEqual(hem["clipped"], [])
        self.assertFalse(hem["on_body"])
    def test_placement_decides_inside_before_display_rounding(self) -> None:
        # y just past the bottom edge: h = -21.26 -> y = 100 + (1 + 21.26/170) * 800 = 1000.047 -> clipped
        self._write_frames(["F3,edge,1000,1000,100,900,500"])
        self._write_garments(["X9,floor test,dress,S,160.32,,"])
        payload = self._ok_json("edges", "P1", "X9", "F3")
        hem = payload["edges"][0]
        self.assertEqual(hem["y_px"], 1000.0)
        self.assertFalse(hem["inside"])
        self.assertEqual(hem["clipped"], ["bottom"])
    def test_centre_outside_frame_is_rejected(self) -> None:
        self._write_frames(["F4,far left,1000,1000,100,900,-10"])
        self._assert_data_error(self._args("edges", "P1", "X1", "F4", "--size", "S"), "center_x_px")
        self._write_frames(["F5,far right,1000,1000,100,900,1100"])
        self._assert_data_error(self._args("edges", "P1", "X1", "F5", "--size", "S"), "center_x_px")
    def test_sideways_clipping_uses_the_drawn_line(self) -> None:
        # P1 Ann: height 170, shoulder 38; F2 span 800 -> half line = 38 * 800 / (2 * 170) = 89.41 px
        # centre 60: left end 60 - 89.41 = -29.41 -> clipped left, although the centre is inside
        hem = self._ok_json("edges", "P1", "X1", "F2", "--size", "S")["edges"][0]
        self.assertFalse(hem["inside"])
        self.assertEqual(hem["clipped"], ["left"])
        # centre 950: right end 950 + 89.41 = 1039.41 -> clipped right
        self._write_frames(["F6,right edge,1000,1000,100,900,950"])
        hem = self._ok_json("edges", "P1", "X1", "F6", "--size", "S")["edges"][0]
        self.assertFalse(hem["inside"])
        self.assertEqual(hem["clipped"], ["right"])
        # centre 900: right end 989.41 -> fully inside
        self._write_frames(["F7,inside,1000,1000,100,900,900"])
        hem = self._ok_json("edges", "P1", "X1", "F7", "--size", "S")["edges"][0]
        self.assertTrue(hem["inside"])
        self.assertEqual(hem["clipped"], [])
    def test_line_end_exactly_on_the_frame_edge_counts_as_inside(self) -> None:
        # choose centre and shoulder so the right end lands exactly on width_px
        # P1: height 170, shoulder 34; F8 span 1000 -> half line = 34 * 1000 / 340 = 100 px exactly
        self._write_profiles(["P1,Ann,170,34,60,75"])
        self._write_frames(["F8,edge,1100,1000,100,1100,1000"])
        hem = self._ok_json("edges", "P1", "X1", "F8", "--size", "S")["edges"][0]
        self.assertTrue(hem["inside"])
        self.assertEqual(hem["clipped"], [])
        # one pixel further left puts the right end at 1101 -> clipped right
        self._write_frames(["F8,edge,1100,1000,100,1100,1001"])
        hem = self._ok_json("edges", "P1", "X1", "F8", "--size", "S")["edges"][0]
        self.assertFalse(hem["inside"])
        self.assertEqual(hem["clipped"], ["right"])
    def test_sideways_clipping_uses_unrounded_line_end(self) -> None:
        # P1 Ann: height 170, shoulder 38; frame span 895 -> half line = 38 * 895 / 340 = 100.0294 px
        # centre 100: left end = -0.0294 px -> clipped left, although the drawn x1 rounds to 0.0
        self._write_frames(["F8,inside,1000,1000,100,995,100"])
        hem = self._ok_json("edges", "P1", "X1", "F8", "--size", "S")["edges"][0]
        self.assertFalse(hem["inside"])
        self.assertEqual(hem["clipped"], ["left"])
        svg = self._ok("svg", "P1", "X1", "F8", "--size", "S")
        line = _svg_line(svg, "hem")
        self.assertEqual(line.get("x1"), "0.0")
        self.assertEqual(line.get("x2"), "200.0")
        # centre 900: right end = 1000.0294 px -> clipped right, although the drawn x2 rounds to 1000.0
        self._write_frames(["F8,inside,1000,1000,100,995,900"])
        hem = self._ok_json("edges", "P1", "X1", "F8", "--size", "S")["edges"][0]
        self.assertFalse(hem["inside"])
        self.assertEqual(hem["clipped"], ["right"])
        svg = self._ok("svg", "P1", "X1", "F8", "--size", "S")
        line = _svg_line(svg, "hem")
        self.assertEqual(line.get("x1"), "800.0")
        self.assertEqual(line.get("x2"), "1000.0")
        # span 894 -> half line = 99.9176 px: centre 100 gives left end 0.0824 px -> inside
        self._write_frames(["F9,inside,1000,1000,101,995,100"])
        hem = self._ok_json("edges", "P1", "X1", "F9", "--size", "S")["edges"][0]
        self.assertTrue(hem["inside"])
        self.assertEqual(hem["clipped"], [])
    # ------------------------------------------------------------------ #
    # SVG
    # ------------------------------------------------------------------ #
    def test_svg_document_structure(self) -> None:
        document = self._ok("svg", "P1", "X1", "F1", "--size", "S")
        root = ET.fromstring(document)
        self.assertEqual(root.tag, f"{NS}svg")
        self.assertEqual(root.get("width"), "1000")
        self.assertEqual(root.get("height"), "1000")
        self.assertEqual(root.get("viewBox"), "0 0 1000 1000")
        title = root.find(f"{NS}title")
        self.assertIsNotNone(title)
        self.assertIn("Ann (P1)", title.text)
        self.assertIn("test shirt size S", title.text)
        self.assertIn("estimated placement", title.text)
        edges = root.find(f"{NS}g[@id='edges']")
        self.assertEqual([line.get("id") for line in edges], ["edge-hem", "edge-cuff"])
        points = root.find(f"{NS}g[@id='points']")
        self.assertEqual([dot.get("id") for dot in points], ["dot-hem", "dot-cuff"])
        labels = root.find(f"{NS}g[@id='labels']")
        self.assertEqual([node.get("id") for node in labels], ["label-hem", "label-cuff"])
    def test_svg_groups_and_styles(self) -> None:
        document = self._ok("svg", "P1", "X1", "F1", "--size", "S")
        root = ET.fromstring(document)
        edges = root.find(f"{NS}g[@id='edges']")
        self.assertEqual(edges.get("stroke"), mh.HEM_COLOUR)
        self.assertEqual(edges.get("stroke-width"), "3")
        self.assertEqual(edges.get("stroke-dasharray"), "10 8")
        self.assertEqual(root.find(f"{NS}g[@id='points']").get("fill"), mh.HEM_COLOUR)
        labels = root.find(f"{NS}g[@id='labels']")
        self.assertEqual(labels.get("font-size"), "22")
        self.assertEqual(labels.get("fill"), mh.HEM_COLOUR)
    def test_svg_coordinates_for_hand_computed_example(self) -> None:
        document = self._ok("svg", "P1", "X1", "F1", "--size", "S")
        # shoulder width 38 on a 170 cm body over an 800 px span -> half width 38 * 800 / (2*170) = 89.4118
        # left = 500 - 89.4118 = 410.588 -> 410.6 ; right = 589.4118 -> 589.4 ; label x = 599.4
        hem = _svg_line(document, "hem")
        self.assertEqual(hem.get("x1"), "410.6")
        self.assertEqual(hem.get("x2"), "589.4")
        self.assertEqual(hem.get("y1"), "528.0")
        self.assertEqual(hem.get("y2"), "528.0")
        cuff = _svg_line(document, "cuff")
        self.assertEqual(cuff.get("y1"), "504.4")
        root = ET.fromstring(document)
        dots = {d.get("id"): d for d in root.find(f"{NS}g[@id='points']")}
        self.assertEqual(dots["dot-hem"].get("cx"), "500.0")
        self.assertEqual(dots["dot-hem"].get("cy"), "528.0")
        self.assertEqual(dots["dot-cuff"].get("cy"), "504.4")
        self.assertEqual(dots["dot-hem"].get("r"), "7")
        label = root.find(f"{NS}g[@id='labels']")[0]
        self.assertEqual(label.get("x"), "599.4")
        self.assertEqual(label.get("y"), "528.0")
    def test_svg_labels_use_short_heights_and_where(self) -> None:
        document = self._ok("svg", "P1", "X1", "F1", "--size", "S")
        self.assertEqual(_svg_text(document, "hem"), "hem 79.1 cm — 11 cm below hip level")
        self.assertEqual(_svg_text(document, "cuff"), "sleeve cuff 84.1 cm — 5 cm above wrist level")
    def test_svg_for_trousers_has_single_edge(self) -> None:
        document = self._ok("svg", "P1", "X2", "F1")
        root = ET.fromstring(document)
        self.assertEqual(len(root.find(f"{NS}g[@id='edges']")), 1)
        self.assertEqual(_svg_line(document, "leg").get("y1"), "876.5")
        self.assertEqual(_svg_text(document, "leg"), "trouser leg hem 5 cm — 1.6 cm below ankle level")
    def test_svg_escapes_special_characters(self) -> None:
        self._write_garments(["X1,a & b <shirt>,shirt,S,60,55,"])
        self._write_frames(["F1,full & <1000>,1000,1000,100,900,500"])
        document = self._ok("svg", "P1", "X1", "F1", "--size", "S")
        self.assertIn("a &amp; b &lt;shirt&gt;", document)
        self.assertIn("full &amp; &lt;1000&gt;", document)
        ET.fromstring(document)  # still well-formed
    def test_svg_keeps_edges_outside_the_frame_at_true_position(self) -> None:
        # Bea on F1 wearing X3 (length 100): shoulder 160*0.818 = 130.88 -> hem 30.88 -> inside.
        # Use a frame whose bottom is above the hem: head 100, floor 300 (span 200), height 300 -> y of hem = 100 + (1-30.88/160)*200 = 261.4
        self._write_frames(["F6,short,1000,250,100,300,500"])
        payload = self._ok_json("edges", "P2", "X3", "F6")
        hem = payload["edges"][0]
        self.assertEqual(hem["height_from_floor_cm"], 30.9)
        self.assertFalse(hem["inside"])
        self.assertEqual(hem["clipped"], ["bottom"])
        self.assertEqual(hem["y_px"], 261.4)
        document = self._ok("svg", "P2", "X3", "F6")
        self.assertEqual(_svg_line(document, "hem").get("y1"), "261.4")
    def test_svg_out_writes_file_and_message(self) -> None:
        out = self.dir / "out.svg"
        text = self._ok("svg", "P1", "X1", "F1", "--size", "S", "--out", str(out))
        self.assertEqual(text, f"Wrote garment edges: {out} (1000×1000 px, 2 edges)\n")
        self.assertEqual(out.read_text(encoding="utf-8"), self._ok("svg", "P1", "X1", "F1", "--size", "S"))
    def test_svg_out_overwrites_existing_file(self) -> None:
        out = self.dir / "out.svg"
        out.write_text("old", encoding="utf-8")
        self._ok("svg", "P1", "X1", "F1", "--size", "S", "--out", str(out))
        self.assertTrue(out.read_text(encoding="utf-8").startswith("<?xml"))
    def test_svg_out_reports_write_error(self) -> None:
        missing_dir = self.dir / "no-such-dir" / "out.svg"
        self._assert_data_error(self._args("svg", "P1", "X1", "F1", "--size", "S", "--out", str(missing_dir)), "cannot write file")
    def test_svg_json_without_out(self) -> None:
        payload = self._ok_json("svg", "P1", "X1", "F1", "--size", "S")
        self.assertIsNone(payload["output_path"])
        self.assertTrue(payload["svg"].startswith("<?xml"))
        self.assertEqual(len(payload["edges"]), 2)
    def test_svg_json_with_out(self) -> None:
        out = self.dir / "out.svg"
        payload = self._ok_json("svg", "P1", "X1", "F1", "--size", "S", "--out", str(out))
        self.assertEqual(payload["output_path"], str(out))
        self.assertEqual(out.read_text(encoding="utf-8"), payload["svg"])
    # ------------------------------------------------------------------ #
    # CLI behaviour
    # ------------------------------------------------------------------ #
    def test_flags_work_before_and_after_command(self) -> None:
        before = self._ok("edges", "P1", "X1", "F1", "--size", "S")
        code, out, err = _run(
            [
                "edges",
                "P1",
                "X1",
                "F1",
                "--size",
                "S",
                "--profiles",
                str(self.profiles_path),
                "--frames",
                str(self.frames_path),
                "--garments",
                str(self.garments_path),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(out, before)
    def test_usage_errors_exit_with_code_1(self) -> None:
        for argv in (
            [],
            ["nope"],
            ["edges"],
            ["edges", "P1"],
            ["edges", "P1", "X1"],
            ["edges", "P1", "X1", "F1", "--size"],
            ["summary", "--unknown"],
        ):
            with self.subTest(argv=argv):
                code, out, err = _run(argv)
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertIn("error:", err)
    def test_help_exits_zero(self) -> None:
        code, out, err = _run(["--help"])
        self.assertEqual(code, 0)
        self.assertIn("mirror_hem.py", out)
        self.assertEqual(err, "")
    def test_version_flag_not_defined_is_usage_error(self) -> None:
        code, out, err = _run(["--version"])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
    def test_bom_extra_columns_and_spaces_are_tolerated(self) -> None:
        self._write_profiles(
            [" P1 , Ann , 170 , 38 , 60 , 75 , extra"],
            header=PROFILE_HEADER + ",comment",
            encoding="utf-8-sig",
        )
        self._write_frames(
            [" F1 , full 1000 , 1000 , 1000 , 100 , 900 , 500 , note"],
            header=FRAME_HEADER + ",note",
            encoding="utf-8-sig",
        )
        self._write_garments(
            [" X1 , test shirt , shirt , S , 60 , 55 , , extra"],
            header=GARMENT_HEADER + ",comment",
            encoding="utf-8-sig",
        )
        payload = self._ok_json("edges", "P1", "X1", "F1")
        self.assertEqual(payload["profile"]["profile_name"], "Ann")
        self.assertEqual(payload["garment"]["garment_name"], "test shirt")
        self.assertEqual(len(payload["edges"]), 2)
    def test_crlf_line_endings(self) -> None:
        self._write_profiles(["P1,Ann,170,38,60,75"], newline="\r\n")
        payload = self._ok_json("profiles")
        self.assertEqual(payload["profiles"][0]["height_cm"], 170.0)
    def test_decimal_notation_accepted_for_cm_values(self) -> None:
        self._write_profiles(["P1,Ann,1.7E2,38,60,75"])
        self._write_garments(["X1,test shirt,shirt,S,60.0,55.00,"])
        payload = self._ok_json("edges", "P1", "X1", "F1")
        self.assertEqual(payload["profile"]["height_cm"], 170.0)
        self.assertEqual(payload["garment"]["length_cm"], 60.0)
    # ------------------------------------------------------------------ #
    # Data directory lookup and environment override
    # ------------------------------------------------------------------ #
    def test_default_data_dir(self) -> None:
        self.assertEqual(mh.default_data_dir(REPO), REPO / "data")
        self.assertEqual(mh.default_data_dir(Path("/no/such/dir"), REPO), REPO / "data")
        self.assertEqual(mh.default_data_dir(Path("/no/such/dir"), self.dir), Path("/no/such/dir") / "data")
        fake = self.dir / "installed"
        (fake / "data").mkdir(parents=True)
        (fake / "data" / "garments.csv").write_text(GARMENT_HEADER + "\n", encoding="utf-8")
        self.assertEqual(mh.default_data_dir(fake), fake / "data")
    def test_default_data_dir_env_override(self) -> None:
        env_root = self.dir / "env-data"
        (env_root / "data").mkdir(parents=True)
        (env_root / "data" / "garments.csv").write_text(GARMENT_HEADER + "\n", encoding="utf-8")
        with _env("MIRROR_HEM_DATA_DIR", None):
            self.assertEqual(mh.default_data_dir(REPO), REPO / "data")
        with _env("MIRROR_HEM_DATA_DIR", str(env_root)):
            self.assertEqual(mh.default_data_dir(REPO), env_root / "data")
        with _env("MIRROR_HEM_DATA_DIR", f"  {env_root / 'data'}  "):
            self.assertEqual(mh.default_data_dir(REPO), env_root / "data")
        flat = self.dir / "flat-env"
        flat.mkdir()
        (flat / "garments.csv").write_text(GARMENT_HEADER + "\n", encoding="utf-8")
        with _env("MIRROR_HEM_DATA_DIR", str(flat)):
            self.assertEqual(mh.default_data_dir(REPO), flat)
    def test_default_data_dir_env_override_ignored_when_invalid(self) -> None:
        (self.dir / "empty_env").mkdir()
        for value in (str(self.dir / "empty_env"), "", "   ", str(self.dir / "does-not-exist")):
            with self.subTest(value=value), _env("MIRROR_HEM_DATA_DIR", value):
                self.assertEqual(mh.default_data_dir(REPO), REPO / "data")
                self.assertEqual(mh.default_data_dir(Path("/no/such/dir"), self.dir), Path("/no/such/dir") / "data")
    def test_env_override_used_by_cli(self) -> None:
        env_root = self.dir / "env-cli"
        (env_root / "data").mkdir(parents=True)
        _write(env_root / "data" / "body_profiles.csv", PROFILE_HEADER, ["E1,Env,170,38,60,75"])
        _write(env_root / "data" / "frames.csv", FRAME_HEADER, ["E1,env frame,1000,1000,100,900,500"])
        _write(env_root / "data" / "garments.csv", GARMENT_HEADER, ["E1,env dress,dress,S,100,,"])
        env = {**os.environ, "MIRROR_HEM_DATA_DIR": str(env_root)}
        result = subprocess.run(
            [sys.executable, str(REPO / "mirror_hem.py"), "profiles"],
            cwd=self.dir,
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "E1 Env: height=170 cm, shoulder=38, arm=60, inseam=75\n")
        result = subprocess.run(
            [sys.executable, str(REPO / "mirror_hem.py"), "profiles", "--profiles", str(self.profiles_path)],
            cwd=self.dir,
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P1 Ann", result.stdout)
    def test_invalid_env_override_falls_back_in_cli(self) -> None:
        env = {**os.environ, "MIRROR_HEM_DATA_DIR": str(self.dir / "does-not-exist")}
        result = subprocess.run(
            [sys.executable, str(REPO / "mirror_hem.py"), "summary"],
            cwd=self.dir,
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("Placements: 480"))
    # ------------------------------------------------------------------ #
    # Lookup errors
    # ------------------------------------------------------------------ #
    def test_unknown_profile_and_frame_and_garment(self) -> None:
        self._assert_data_error(self._args("edges", "Zoe", "X1", "F1"), "Unknown profile: 'Zoe'")
        self._assert_data_error(self._args("edges", "P1", "X1", "F9"), "Unknown frame: 'F9'")
        self._assert_data_error(self._args("edges", "P1", "G99", "F1"), "Unknown garment: 'G99'")
    def test_available_lists_in_errors(self) -> None:
        err = self._assert_data_error(self._args("edges", "Zoe", "X1", "F1"), "P1 (Ann)")
        self.assertIn("P1 (Ann)", err)
        self.assertIn("P2 (Bea)", err)
        err = self._assert_data_error(self._args("edges", "P1", "X1", "F9"))
        self.assertIn("F1 (full 1000)", err)
        self.assertIn("F2 (off centre)", err)
        err = self._assert_data_error(self._args("edges", "P1", "G99", "F1"))
        self.assertIn("X1 (test shirt)", err)
        self.assertIn("X2 (test trousers)", err)
    def test_ambiguous_names_need_an_id(self) -> None:
        self._write_profiles(["P1,Ann,170,38,60,75", "P2,Ann,160,36,55,70"])
        self._assert_data_error(self._args("edges", "Ann", "X1", "F1"), "ambiguous (matches P1, P2)")
        self._write_frames(["F1,same,1000,1000,100,900,500", "F2,same,1000,1000,100,900,500"])
        self._assert_data_error(self._args("edges", "P1", "X1", "same"), "ambiguous (matches F1, F2)")
        self._write_garments(
            [
                "X1,same name,shirt,S,60,55,",
                "X2,same name,dress,S,100,,",
            ]
        )
        self._assert_data_error(self._args("edges", "P1", "same name", "F1"), "ambiguous (matches X1, X2)")
    def test_id_takes_precedence_over_other_name(self) -> None:
        self._write_profiles(["P1,Bea,170,38,60,75", "P2,Ann,160,36,55,70"])
        payload = self._ok_json("edges", "P2", "X1", "F1", "--size", "S")
        self.assertEqual(payload["profile"]["profile_id"], "P2")
        self.assertEqual(payload["profile"]["profile_name"], "Ann")
    def test_unknown_or_empty_size(self) -> None:
        self._assert_data_error(self._args("edges", "P1", "X1", "F1", "--size", "XXL"), "Unknown size 'XXL' for garment X1")
        err = self._assert_data_error(self._args("edges", "P1", "X1", "F1", "--size", "  "), "Empty size")
        self.assertIn("Empty size", err)
        self._assert_data_error(self._args("edges", "P1", "X1", "F1", "--size", "xxl"), "available: S, M")
    # ------------------------------------------------------------------ #
    # Validation: files and headers
    # ------------------------------------------------------------------ #
    def test_missing_files(self) -> None:
        missing = self.dir / "missing.csv"
        self._assert_data_error(self._args("summary", profiles=missing), "Missing body profiles file")
        self._assert_data_error(self._args("summary", frames=missing), "Missing frames file")
        self._assert_data_error(self._args("summary", garments=missing), "Missing garments file")
    def test_missing_header_and_columns(self) -> None:
        self.profiles_path.write_text("", encoding="utf-8")
        self._assert_data_error(self._args("profiles"), "missing CSV header")
        self.profiles_path.write_text("\n\n", encoding="utf-8")
        self._assert_data_error(self._args("profiles"), "missing CSV header")
        # a file that starts straight with data treats the first row as the header
        _write(self.profiles_path, "", ["P1,Ann,170,38,60,75"])
        self._assert_data_error(self._args("profiles"), "missing required columns")
        _write(self.profiles_path, "profile_id,profile_name,height_cm,shoulder_cm,arm_cm", ["P1,Ann,170,38,60"])
        self._assert_data_error(self._args("profiles"), "missing required columns: inseam_cm")
        _write(self.garments_path, "garment_id,garment_name,size", ["X1,a,S"])
        self._assert_data_error(self._args("garments"), "missing required columns")
    def test_duplicate_column_names_are_rejected(self) -> None:
        _write(self.profiles_path, PROFILE_HEADER + ",height_cm", ["P1,Ann,170,38,60,75,170"])
        self._assert_data_error(self._args("profiles"), "duplicate CSV column")
    def test_malformed_rows(self) -> None:
        self._assert_profiles_error(["P1,Ann,170,38,60"], "malformed row")
        self._assert_profiles_error(["P1,Ann,170,38,60,75,extra"], "malformed row")
        self._assert_frames_error(["F1,full,1000,1000,100,900"], "malformed row")
        self._assert_garments_error(["X1,shirt,shirt,S,60,55"], "malformed row")
    def test_bad_quoting_is_rejected(self) -> None:
        self._assert_profiles_error(['P1,"Ann,170,38,60,75'], "CSV error")
    def test_invalid_utf8(self) -> None:
        self.profiles_path.write_bytes(b"profile_id,profile_name\n\xff\xfe\n")
        self._assert_data_error(self._args("profiles"), "not valid UTF-8")
    def test_unreadable_file_is_reported(self) -> None:
        # a directory where a file is expected cannot be opened
        self.profiles_path.unlink()
        self.profiles_path.mkdir()
        self._assert_data_error(self._args("profiles"), "cannot open file")
    def test_empty_tables_are_rejected(self) -> None:
        self._assert_profiles_error([], "no body profiles found")
        self._write_profiles(["P1,Ann,170,38,60,75"])
        self._write_frames([])
        self._assert_data_error(self._args("frames"), "no frames found")
        self._write_frames(["F1,full,1000,1000,100,900,500"])
        self._write_garments([])
        self._assert_data_error(self._args("garments"), "no garment sizes found")
    def test_blank_lines_are_skipped(self) -> None:
        _write(self.profiles_path, PROFILE_HEADER, ["P1,Ann,170,38,60,75", "", "P2,Bea,160,36,55,70"])
        payload = self._ok_json("profiles")
        self.assertEqual(len(payload["profiles"]), 2)
    # ------------------------------------------------------------------ #
    # Validation: profiles
    # ------------------------------------------------------------------ #
    def test_profile_id_and_name_required(self) -> None:
        self._assert_profiles_error([" ,Ann,170,38,60,75"], "empty profile_id")
        self._assert_profiles_error(["P1, ,170,38,60,75"], "empty profile_name for P1")
    def test_duplicate_profile_id_and_case_collision(self) -> None:
        self._assert_profiles_error(["P1,Ann,170,38,60,75", "P1,Bea,160,36,55,70"], "duplicate profile_id 'P1'")
        self._assert_profiles_error(["P1,Ann,170,38,60,75", "p1,Bea,160,36,55,70"], "profile_id 'p1' differs only in letter case from 'P1'")
    def test_invalid_profile_numbers(self) -> None:
        for raw in ("abc", "", "nan", "inf", "-inf", "1_000", "1e60", "1e-60", "170cm"):
            with self.subTest(raw=raw):
                self._assert_profiles_error([f"P1,Ann,{raw},38,60,75"], "invalid height_cm")
    def test_non_positive_profile_values(self) -> None:
        self._assert_profiles_error(["P1,Ann,0,38,60,75"], "height_cm must be positive")
        self._assert_profiles_error(["P1,Ann,-170,38,60,75"], "height_cm must be positive")
        self._assert_profiles_error(["P1,Ann,170,0,60,75"], "shoulder_cm must be positive")
        self._assert_profiles_error(["P1,Ann,170,38,0,75"], "arm_cm must be positive")
        self._assert_profiles_error(["P1,Ann,170,38,60,-5"], "inseam_cm must be positive")
    def test_arm_must_be_shorter_than_shoulder_height(self) -> None:
        # 170 * 0.818 = 139.06
        self._assert_profiles_error(["P1,Ann,170,38,139.06,75"], "arm_cm 139.06 must be less than 0.818 × height_cm (139.06 cm)")
        self._assert_profiles_error(["P1,Ann,170,38,140,75"], "must be less than 0.818 × height_cm")
        self._write_profiles(["P1,Ann,170,38,139.05,75"])
        self.assertEqual(self._ok_json("profiles")["profiles"][0]["arm_cm"], 139.1)
    def test_inseam_must_be_shorter_than_hip_height(self) -> None:
        # 170 * 0.53 = 90.1
        self._assert_profiles_error(["P1,Ann,170,38,60,90.1"], "inseam_cm 90.1 must be less than 0.530 × height_cm (90.1 cm)")
        self._assert_profiles_error(["P1,Ann,170,38,60,95"], "must be less than 0.530 × height_cm")
        self._write_profiles(["P1,Ann,170,38,60,90.09"])
        self.assertEqual(self._ok_json("profiles")["profiles"][0]["inseam_cm"], 90.1)
    # ------------------------------------------------------------------ #
    # Validation: frames
    # ------------------------------------------------------------------ #
    def test_empty_frame_id_or_name(self) -> None:
        self._assert_frames_error([" ,full,1000,1000,100,900,500"], "empty frame_id")
        self._assert_frames_error(["F1, ,1000,1000,100,900,500"], "empty frame_name for F1")
    def test_duplicate_frame_id_and_case_collision(self) -> None:
        self._assert_frames_error(["F1,full,1000,1000,100,900,500", "F1,again,1000,1000,100,900,500"], "duplicate frame_id 'F1'")
        self._assert_frames_error(["F1,full,1000,1000,100,900,500", "f1,again,1000,1000,100,900,500"], "frame_id 'f1' differs only in letter case from 'F1'")
    def test_pixel_values_must_be_whole_numbers(self) -> None:
        for col, raw in (("width", "1000.5"), ("height", "1000.0"), ("head", "1e2"), ("floor", "900px"), ("center", "500.1"), ("width", "1_000")):
            with self.subTest(col=col, raw=raw):
                row = {"width": "1000", "height": "1000", "head": "100", "floor": "900", "center": "500"}
                row[col] = raw
                self._assert_frames_error([f"F1,full,{row['width']},{row['height']},{row['head']},{row['floor']},{row['center']}"], "must be a whole number")
    def test_absurd_pixel_integer_is_rejected(self) -> None:
        self._assert_frames_error(["F1,full," + "9" * 30 + ",1000,100,900,500"], "must be a whole number")
    def test_non_positive_frame_size(self) -> None:
        self._assert_frames_error(["F1,full,0,1000,100,900,500"], "width_px must be positive")
        self._assert_frames_error(["F1,full,1000,-5,100,900,500"], "height_px must be positive")
    def test_head_top_and_floor_order(self) -> None:
        self._assert_frames_error(["F1,full,1000,1000,900,900,500"], "must be above floor_y_px")
        self._assert_frames_error(["F1,full,1000,1000,950,900,500"], "must be above floor_y_px")
    def test_head_top_must_be_above_frame_bottom(self) -> None:
        self._assert_frames_error(["F1,full,1000,1000,1000,1100,500"], "must be above the bottom of the frame")
    def test_floor_must_be_below_frame_top(self) -> None:
        self._assert_frames_error(["F1,full,1000,1000,-200,0,500"], "floor_y_px (0) must be below the top of the frame")
        self._assert_frames_error(["F1,full,1000,1000,-200,-5,500"], "must be below the top of the frame")
    def test_cropped_frames_are_valid(self) -> None:
        self._write_frames(["F1,cropped head,1080,1350,-120,1290,540", "F2,cropped feet,1080,1350,40,1450,540"])
        payload = self._ok_json("frames")
        self.assertEqual(payload["frames"][0]["body_span_px"], 1410)
        self.assertEqual(payload["frames"][1]["body_span_px"], 1410)
    def test_center_x_range(self) -> None:
        self._assert_frames_error(["F1,full,1000,1000,100,900,-1"], "center_x_px (-1) must be between 0 and width_px (1000)")
        self._assert_frames_error(["F1,full,1000,1000,100,900,1001"], "center_x_px (1001) must be between 0 and width_px (1000)")
    def test_boundary_frame_values_are_accepted(self) -> None:
        self._write_frames(["F1,edge,1000,1000,0,1000,0", "F2,edge,1000,1000,0,1000,1000"])
        payload = self._ok_json("frames")
        self.assertEqual(payload["frames"][0]["center_x_px"], 0)
        self.assertEqual(payload["frames"][1]["center_x_px"], 1000)
    # ------------------------------------------------------------------ #
    # Validation: garments
    # ------------------------------------------------------------------ #
    def test_garment_id_name_type_size_required(self) -> None:
        self._assert_garments_error([" ,shirt,shirt,S,60,,"], "empty garment_id")
        self._assert_garments_error(["X1, ,shirt,S,60,,"], "empty garment_name for X1")
        self._assert_garments_error(["X1,shirt, ,S,60,,"], "empty garment_type for X1")
        self._assert_garments_error(["X1,shirt,shirt, ,60,,"], "empty size for X1")
    def test_duplicate_garment_size_and_case_collision(self) -> None:
        self._assert_garments_error(["X1,shirt,shirt,S,60,,", "X1,shirt,shirt,S,62,,"], "duplicate size 'S' for garment 'X1'")
        self._assert_garments_error(["X1,shirt,shirt,S,60,,", "X1,shirt,shirt,s,62,,"], "duplicate size 's' for garment 'X1'")
        self._assert_garments_error(["X1,shirt,shirt,S,60,,", "x1,shirt,shirt,M,62,,"], "garment_id 'x1' differs only in letter case from 'X1'")
    def test_garment_must_measure_at_least_one_part(self) -> None:
        self._assert_garments_error(["X1,shirt,shirt,S,,,"], "must give at least one of length_cm, sleeve_cm or inseam_cm")
    def test_garment_measurements_must_be_positive_numbers(self) -> None:
        for raw in ("0", "-5", "abc", "nan", "inf", "1_0", "1e60"):
            with self.subTest(raw=raw):
                self._assert_garments_error([f"X1,shirt,shirt,S,{raw},,"], "length_cm")
        self._assert_garments_error(["X1,shirt,shirt,S,60,-1,"], "sleeve_cm must be positive")
        self._assert_garments_error(["X1,shirt,shirt,S,60,,abc"], "invalid inseam_cm")
    def test_sizes_of_one_garment_must_measure_the_same_parts(self) -> None:
        self._assert_garments_error(
            ["X1,shirt,shirt,S,60,55,", "X1,shirt,shirt,M,64,,", ],
            "measures different parts on different sizes",
        )
        self._assert_garments_error(
            ["X1,shirt,shirt,S,60,55,", "X1,shirt,shirt,M,64,56,70"],
            "measures different parts on different sizes",
        )
    def test_sizes_of_one_garment_must_keep_name_and_type(self) -> None:
        self._assert_garments_error(
            ["X1,shirt,shirt,S,60,,", "X1,other name,shirt,M,64,,"],
            "mixes names or types across sizes",
        )
        self._assert_garments_error(
            ["X1,shirt,shirt,S,60,,", "X1,shirt,dress,M,64,,"],
            "mixes names or types across sizes",
        )
    def test_garment_type_is_case_folded(self) -> None:
        self._write_garments(["X1,shirt,Shirt,S,60,,"])
        payload = self._ok_json("garments")
        self.assertEqual(payload["garments"][0]["garment_type"], "shirt")
    # ------------------------------------------------------------------ #
    # Direct function checks
    # ------------------------------------------------------------------ #
    def test_loaders_return_decimal_and_int_values(self) -> None:
        profiles = mh.load_profiles(self.profiles_path)
        frames = mh.load_frames(self.frames_path)
        rows = mh.load_garments(self.garments_path)
        self.assertEqual(profiles[0].height_cm, Decimal("170"))
        self.assertIsInstance(profiles[0].inseam_cm, Decimal)
        self.assertEqual(frames[0].width_px, 1000)
        self.assertIsInstance(frames[0].width_px, int)
        self.assertEqual(frames[0].body_span_px, 800)
        self.assertEqual(rows[0].length_cm, Decimal("60"))
        self.assertIsNone(rows[0].inseam_cm)
        self.assertIsNone(rows[2].length_cm)
        self.assertEqual(rows[2].inseam_cm, Decimal("70"))
    def test_ladder_and_describe_height_directly(self) -> None:
        profile = mh.load_profiles(self.profiles_path)[0]
        ladder = mh._ladder(profile)
        self.assertEqual(ladder[0][0], "floor")
        self.assertEqual(ladder[-1][0], "top_of_head")
        self.assertEqual(ladder[-1][1], Decimal("170"))
        where, between, on_body = mh._describe_height(Decimal("90.1"), profile)
        self.assertEqual(where, "at hip level")
        self.assertEqual(between, ["knee", "hip"])
        self.assertTrue(on_body)
        where, between, on_body = mh._describe_height(Decimal("200"), profile)
        self.assertEqual(where, "30 cm above the top of the head")
        self.assertIsNone(between)
        self.assertFalse(on_body)
    def test_describe_cuff_directly(self) -> None:
        profile = mh.load_profiles(self.profiles_path)[0]
        wrist = profile.height_cm * mh.SHOULDER_FRACTION - profile.arm_cm
        where, delta, on_body = mh._describe_cuff(wrist, wrist, profile)
        self.assertEqual(where, "at wrist level")
        self.assertEqual(delta, Decimal("0"))
        self.assertTrue(on_body)
        where, delta, on_body = mh._describe_cuff(wrist - Decimal("12.34"), wrist, profile)
        self.assertEqual(where, "12.3 cm below wrist level")
        self.assertEqual(delta, Decimal("-12.34"))
        where, delta, on_body = mh._describe_cuff(Decimal("-1"), wrist, profile)
        self.assertFalse(on_body)
    def test_build_edges_directly_matches_cli(self) -> None:
        profiles = mh.load_profiles(self.profiles_path)
        frames = mh.load_frames(self.frames_path)
        rows = mh.load_garments(self.garments_path)
        direct = mh.build_edges(profiles, frames, rows, "P1", "X1", "F1", "S")
        cli = self._ok_json("edges", "P1", "X1", "F1", "--size", "S")
        self.assertEqual(json.loads(json.dumps(direct)), cli)
if __name__ == "__main__":
    unittest.main()
