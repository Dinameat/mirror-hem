#!/usr/bin/env python3
"""MirrorHem: educational CLI that places a garment's hem, sleeve cuff or trouser leg on a
synthetic body and on a described photo frame. The hem-placement layer only: it reads
numbers from CSV files, uses the same estimated body anchors as MirrorMap and MirrorOverlay
and draws a simple SVG. Standard library only. No camera, no image reading, no model.
Author: Dina Torabi (https://github.com/Dinameat)
Copyright (c) 2026 Dina Torabi. Licensed under GPL-3.0-or-later (see LICENSE).
Modified 2026-12-30 for v0.1.1. See CHANGELOG.md.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any, NoReturn
from xml.sax.saxutils import escape

EXIT_OK = 0
EXIT_USAGE = 1
EXIT_DATA_ERROR = 2

PROFILE_COLUMNS = ("profile_id", "profile_name", "height_cm", "shoulder_cm", "arm_cm", "inseam_cm")
FRAME_COLUMNS = (
    "frame_id",
    "frame_name",
    "width_px",
    "height_px",
    "head_top_y_px",
    "floor_y_px",
    "center_x_px",
)
GARMENT_COLUMNS = (
    "garment_id",
    "garment_name",
    "garment_type",
    "size",
    "length_cm",
    "sleeve_cm",
    "inseam_cm",
)
# Estimated body landmark heights as a fraction of stature, measured from the floor.
# Illustrative ratios shared with MirrorMap and MirrorOverlay.
ANCHOR_FRACTIONS = (
    ("top_of_head", Decimal("1.000")),
    ("shoulder", Decimal("0.818")),
    ("bust", Decimal("0.720")),
    ("waist", Decimal("0.620")),
    ("hip", Decimal("0.530")),
    ("knee", Decimal("0.285")),
    ("ankle", Decimal("0.039")),
)
ANCHOR_LABEL = {
    "top_of_head": "the top of the head",
    "shoulder": "shoulder level",
    "bust": "bust level",
    "waist": "waist level",
    "hip": "hip level",
    "knee": "knee level",
    "ankle": "ankle level",
}
SHOULDER_FRACTION = dict(ANCHOR_FRACTIONS)["shoulder"]
HIP_FRACTION = dict(ANCHOR_FRACTIONS)["hip"]
# Tolerance (cm) for saying an edge sits "at" a landmark.
NEAR_CM = Decimal("1.5")
EDGE_KINDS = ("hem", "cuff", "leg")

# SVG style, identical to MirrorOverlay so the two drawings can be layered.
HEM_COLOUR = "#c2185b"
STROKE_WIDTH = 3
DASH = "10 8"
DOT_RADIUS = 7
LABEL_OFFSET = 10
FONT_SIZE = 22

# Keep products and differences exact for the supported input range, including
# the frame span (up to 25 digits). Only divide after forming the numerator.
_WIDE = Context(prec=256)
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


class HemDataError(Exception):
    """Raised when input CSVs or option values break the documented rules (exit code 2)."""


class HemArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that uses the documented usage exit code (1, not argparse's 2)."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")


@dataclass(frozen=True)
class Profile:
    profile_id: str
    profile_name: str
    height_cm: Decimal
    shoulder_cm: Decimal
    arm_cm: Decimal
    inseam_cm: Decimal


@dataclass(frozen=True)
class Frame:
    frame_id: str
    frame_name: str
    width_px: int
    height_px: int
    head_top_y_px: int
    floor_y_px: int
    center_x_px: int

    @property
    def body_span_px(self) -> int:
        return self.floor_y_px - self.head_top_y_px


@dataclass(frozen=True)
class GarmentRow:
    garment_id: str
    garment_name: str
    garment_type: str
    size: str
    index: int
    length_cm: Decimal | None
    sleeve_cm: Decimal | None
    inseam_cm: Decimal | None


# --------------------------------------------------------------------------- #
# Number helpers
# --------------------------------------------------------------------------- #
def _parse_decimal(raw: str, field_name: str, context: str) -> Decimal:
    text = raw.strip()
    if not text or "_" in text:
        raise HemDataError(f"{context}: invalid {field_name} {raw!r}")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise HemDataError(f"{context}: invalid {field_name} {raw!r}") from exc
    if not value.is_finite() or not -50 <= value.adjusted() <= 50 or len(value.as_tuple().digits) > 100:
        raise HemDataError(f"{context}: invalid {field_name} {raw!r}")
    return value


def _parse_positive_decimal(raw: str, field_name: str, context: str) -> Decimal:
    value = _parse_decimal(raw, field_name, context)
    if value <= 0:
        raise HemDataError(f"{context}: {field_name} must be positive, got {raw.strip()!r}")
    return value


def _parse_whole(raw: str, field_name: str, context: str) -> int:
    """Parse a whole number written with digits only (no decimal point, sign only if negative)."""
    text = raw.strip()
    digits = text[1:] if text.startswith("-") else text
    if not digits or len(digits) > 24 or not digits.isascii() or not digits.isdigit():
        raise HemDataError(f"{context}: {field_name} must be a whole number, got {raw!r}")
    return int(text)


def _round(value: Decimal, places: int) -> Decimal:
    quantum = Decimal(1).scaleb(-places)
    rounded = value.quantize(quantum, rounding=ROUND_HALF_UP, context=_WIDE)
    return rounded if rounded != 0 else Decimal(0).quantize(quantum)  # never "-0.0"


def _out(value: Decimal, places: int) -> float:
    """Decimal -> JSON float, rounded half up to a fixed number of places."""
    return float(_round(value, places))


def _fixed(value: Decimal, places: int) -> str:
    """Decimal -> fixed-point text such as '460.3' (or '180.0'), rounded half up."""
    return format(_round(value, places), "f")


def _num(value: Decimal) -> str:
    """Format a measurement without a pointless trailing .0 (32.0 -> 32, 32.5 -> 32.5)."""
    text = format(_round(value, 6), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


# --------------------------------------------------------------------------- #
# CSV loading and validation
# --------------------------------------------------------------------------- #
def _iter_csv_rows(
    path: Path, label: str, expected: tuple[str, ...]
) -> Iterator[tuple[str, dict[str, str]]]:
    if not path.exists():
        raise HemDataError(f"Missing {label} file: {path}")
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            if not reader.fieldnames or not any(name.strip() for name in reader.fieldnames):
                raise HemDataError(f"{path}: missing CSV header")
            if len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise HemDataError(f"{path}: duplicate CSV column")
            missing = [col for col in expected if col not in reader.fieldnames]
            if missing:
                raise HemDataError(f"{path}: missing required columns: {', '.join(missing)}")
            for row in reader:
                context = f"{path}:{reader.line_num}"
                if None in row or any(v is None for v in row.values()):
                    raise HemDataError(
                        f"{context}: malformed row (expected {len(reader.fieldnames)} columns: "
                        f"{', '.join(reader.fieldnames)})"
                    )
                for column in expected:
                    if _INVALID_XML.search(row[column]):
                        raise HemDataError(f"{context}: invalid XML character in {column}")
                yield context, row
    except UnicodeDecodeError as exc:
        raise HemDataError(f"{path}: file is not valid UTF-8 ({exc})") from exc
    except csv.Error as exc:
        raise HemDataError(f"{path}: CSV error ({exc})") from exc
    except OSError as exc:
        raise HemDataError(f"{path}: cannot open file ({exc})") from exc


def _claim_id(seen: dict[str, str], raw_id: str, field_name: str, context: str) -> None:
    """Record an ID, rejecting exact duplicates and IDs that differ only in letter case."""
    earlier = seen.get(raw_id.lower())
    if earlier is None:
        seen[raw_id.lower()] = raw_id
        return
    if earlier == raw_id:
        raise HemDataError(f"{context}: duplicate {field_name} {raw_id!r}")
    raise HemDataError(
        f"{context}: {field_name} {raw_id!r} differs only in letter case from {earlier!r}"
    )


def load_profiles(path: Path) -> list[Profile]:
    profiles: list[Profile] = []
    seen_ids: dict[str, str] = {}
    for context, row in _iter_csv_rows(path, "body profiles", PROFILE_COLUMNS):
        profile_id = row["profile_id"].strip()
        if not profile_id:
            raise HemDataError(f"{context}: empty profile_id")
        _claim_id(seen_ids, profile_id, "profile_id", context)
        profile_name = row["profile_name"].strip()
        if not profile_name:
            raise HemDataError(f"{context}: empty profile_name for {profile_id}")
        height = _parse_positive_decimal(row["height_cm"], "height_cm", context)
        shoulder = _parse_positive_decimal(row["shoulder_cm"], "shoulder_cm", context)
        arm = _parse_positive_decimal(row["arm_cm"], "arm_cm", context)
        inseam = _parse_positive_decimal(row["inseam_cm"], "inseam_cm", context)
        shoulder_height = _WIDE.multiply(height, SHOULDER_FRACTION)
        if arm >= shoulder_height:
            raise HemDataError(
                f"{context}: arm_cm {_num(arm)} must be less than 0.818 × height_cm "
                f"({_num(shoulder_height)} cm) so the wrist stays above the floor"
            )
        hip_height = _WIDE.multiply(height, HIP_FRACTION)
        if inseam >= hip_height:
            raise HemDataError(
                f"{context}: inseam_cm {_num(inseam)} must be less than 0.530 × height_cm "
                f"({_num(hip_height)} cm) so the crotch stays below hip level"
            )
        profiles.append(
            Profile(
                profile_id=profile_id,
                profile_name=profile_name,
                height_cm=height,
                shoulder_cm=shoulder,
                arm_cm=arm,
                inseam_cm=inseam,
            )
        )
    if not profiles:
        raise HemDataError(f"{path}: no body profiles found")
    return profiles


def load_frames(path: Path) -> list[Frame]:
    frames: list[Frame] = []
    seen_ids: dict[str, str] = {}
    for context, row in _iter_csv_rows(path, "frames", FRAME_COLUMNS):
        frame_id = row["frame_id"].strip()
        if not frame_id:
            raise HemDataError(f"{context}: empty frame_id")
        _claim_id(seen_ids, frame_id, "frame_id", context)
        frame_name = row["frame_name"].strip()
        if not frame_name:
            raise HemDataError(f"{context}: empty frame_name for {frame_id}")
        width = _parse_whole(row["width_px"], "width_px", context)
        height = _parse_whole(row["height_px"], "height_px", context)
        head_top = _parse_whole(row["head_top_y_px"], "head_top_y_px", context)
        floor = _parse_whole(row["floor_y_px"], "floor_y_px", context)
        center = _parse_whole(row["center_x_px"], "center_x_px", context)
        if width <= 0:
            raise HemDataError(f"{context}: width_px must be positive, got {width}")
        if height <= 0:
            raise HemDataError(f"{context}: height_px must be positive, got {height}")
        if head_top >= floor:
            raise HemDataError(
                f"{context}: head_top_y_px ({head_top}) must be above floor_y_px ({floor})"
            )
        if head_top >= height:
            raise HemDataError(
                f"{context}: head_top_y_px ({head_top}) must be above the bottom of the frame ({height})"
            )
        if floor <= 0:
            raise HemDataError(
                f"{context}: floor_y_px ({floor}) must be below the top of the frame (0)"
            )
        if not 0 <= center <= width:
            raise HemDataError(
                f"{context}: center_x_px ({center}) must be between 0 and width_px ({width})"
            )
        frames.append(
            Frame(
                frame_id=frame_id,
                frame_name=frame_name,
                width_px=width,
                height_px=height,
                head_top_y_px=head_top,
                floor_y_px=floor,
                center_x_px=center,
            )
        )
    if not frames:
        raise HemDataError(f"{path}: no frames found")
    return frames


def load_garments(path: Path) -> list[GarmentRow]:
    rows: list[GarmentRow] = []
    ids: dict[str, str] = {}
    names: dict[str, tuple[str, str]] = {}
    measures: dict[str, set[str]] = {}
    seen: set[tuple[str, str]] = set()
    for context, row in _iter_csv_rows(path, "garments", GARMENT_COLUMNS):
        garment_id = row["garment_id"].strip()
        if not garment_id:
            raise HemDataError(f"{context}: empty garment_id")
        earlier_gid = ids.get(garment_id.lower())
        if earlier_gid is not None and earlier_gid != garment_id:
            raise HemDataError(
                f"{context}: garment_id {garment_id!r} differs only in letter case from {earlier_gid!r}"
            )
        ids[garment_id.lower()] = garment_id
        garment_name = row["garment_name"].strip()
        if not garment_name:
            raise HemDataError(f"{context}: empty garment_name for {garment_id}")
        garment_type = row["garment_type"].strip().lower()
        if not garment_type:
            raise HemDataError(f"{context}: empty garment_type for {garment_id}")
        size = row["size"].strip()
        if not size:
            raise HemDataError(f"{context}: empty size for {garment_id}")
        key = (garment_id, size.lower())
        if key in seen:
            raise HemDataError(f"{context}: duplicate size {size!r} for garment {garment_id!r}")
        seen.add(key)
        expected = names.get(garment_id)
        if expected is not None and expected != (garment_name, garment_type):
            raise HemDataError(
                f"{context}: garment {garment_id} mixes names or types across sizes "
                f"({expected[0]!r}/{expected[1]!r} vs {garment_name!r}/{garment_type!r})"
            )
        names[garment_id] = (garment_name, garment_type)
        values: dict[str, Decimal | None] = {}
        measured: set[str] = set()
        for column in ("length_cm", "sleeve_cm", "inseam_cm"):
            raw = row[column].strip()
            if raw:
                values[column] = _parse_positive_decimal(raw, column, context)
                measured.add(column)
            else:
                values[column] = None
        if not measured:
            raise HemDataError(
                f"{context}: garment {garment_id} size {size!r} must give at least one of "
                "length_cm, sleeve_cm or inseam_cm"
            )
        known = measures.get(garment_id)
        if known is not None and known != measured:
            raise HemDataError(
                f"{context}: garment {garment_id} measures different parts on different sizes "
                f"({', '.join(sorted(known))} vs {', '.join(sorted(measured))})"
            )
        measures[garment_id] = measured
        rows.append(
            GarmentRow(
                garment_id=garment_id,
                garment_name=garment_name,
                garment_type=garment_type,
                size=size,
                index=len(rows),
                length_cm=values["length_cm"],
                sleeve_cm=values["sleeve_cm"],
                inseam_cm=values["inseam_cm"],
            )
        )
    if not rows:
        raise HemDataError(f"{path}: no garment sizes found")
    return rows


# --------------------------------------------------------------------------- #
# Lookups
# --------------------------------------------------------------------------- #
def _find_profile(profiles: list[Profile], key: str) -> Profile:
    wanted = key.strip().lower()
    by_id = {p.profile_id.lower(): p for p in profiles}
    if wanted in by_id:
        return by_id[wanted]
    by_name = [p for p in profiles if p.profile_name.lower() == wanted]
    if len(by_name) == 1:
        return by_name[0]
    if len(by_name) > 1:
        ids = ", ".join(p.profile_id for p in by_name)
        raise HemDataError(f"Profile name {key!r} is ambiguous (matches {ids}); use a profile ID")
    available = ", ".join(f"{p.profile_id} ({p.profile_name})" for p in profiles)
    raise HemDataError(f"Unknown profile: {key!r} (available: {available})")


def _find_frame(frames: list[Frame], key: str) -> Frame:
    wanted = key.strip().lower()
    by_id = {f.frame_id.lower(): f for f in frames}
    if wanted in by_id:
        return by_id[wanted]
    by_name = [f for f in frames if f.frame_name.lower() == wanted]
    if len(by_name) == 1:
        return by_name[0]
    if len(by_name) > 1:
        ids = ", ".join(f.frame_id for f in by_name)
        raise HemDataError(f"Frame name {key!r} is ambiguous (matches {ids}); use a frame ID")
    available = ", ".join(f"{f.frame_id} ({f.frame_name})" for f in frames)
    raise HemDataError(f"Unknown frame: {key!r} (available: {available})")


def _garment_sizes(rows: list[GarmentRow], key: str) -> list[GarmentRow]:
    wanted = key.strip().lower()
    by_id: dict[str, list[GarmentRow]] = {}
    by_name: dict[str, list[GarmentRow]] = {}
    for row in rows:
        by_id.setdefault(row.garment_id.lower(), []).append(row)
        by_name.setdefault(row.garment_name.lower(), []).append(row)
    if wanted in by_id:
        return by_id[wanted]
    matches = by_name.get(wanted, [])
    gids = sorted({r.garment_id for r in matches})
    if len(gids) == 1:
        return by_id[gids[0].lower()]
    if len(gids) > 1:
        raise HemDataError(
            f"Garment name {key!r} is ambiguous (matches {', '.join(gids)}); use a garment ID"
        )
    first: dict[str, str] = {}
    for row in rows:
        first.setdefault(row.garment_id, row.garment_name)
    available = ", ".join(f"{gid} ({first[gid]})" for gid in sorted(first))
    raise HemDataError(f"Unknown garment: {key!r} (available: {available})")


def _select_size(rows: list[GarmentRow], size_key: str | None) -> GarmentRow:
    garment_id = rows[0].garment_id
    if size_key is None:
        return rows[len(rows) // 2]
    wanted = size_key.strip().lower()
    if not wanted:
        raise HemDataError(f"Empty size for garment {garment_id}")
    for row in rows:
        if row.size.lower() == wanted:
            return row
    sizes = ", ".join(r.size for r in rows)
    raise HemDataError(f"Unknown size {size_key!r} for garment {garment_id} (available: {sizes})")


# --------------------------------------------------------------------------- #
# Hem placement
# --------------------------------------------------------------------------- #
def _public_profile(profile: Profile) -> dict[str, Any]:
    return {
        "profile_id": profile.profile_id,
        "profile_name": profile.profile_name,
        "height_cm": _out(profile.height_cm, 1),
        "shoulder_cm": _out(profile.shoulder_cm, 1),
        "arm_cm": _out(profile.arm_cm, 1),
        "inseam_cm": _out(profile.inseam_cm, 1),
    }


def _public_frame(frame: Frame) -> dict[str, Any]:
    return {
        "frame_id": frame.frame_id,
        "frame_name": frame.frame_name,
        "width_px": frame.width_px,
        "height_px": frame.height_px,
        "head_top_y_px": frame.head_top_y_px,
        "floor_y_px": frame.floor_y_px,
        "center_x_px": frame.center_x_px,
        "body_span_px": frame.body_span_px,
    }


def _public_garment(row: GarmentRow) -> dict[str, Any]:
    return {
        "garment_id": row.garment_id,
        "garment_name": row.garment_name,
        "garment_type": row.garment_type,
        "size": row.size,
        "length_cm": None if row.length_cm is None else _out(row.length_cm, 1),
        "sleeve_cm": None if row.sleeve_cm is None else _out(row.sleeve_cm, 1),
        "inseam_cm": None if row.inseam_cm is None else _out(row.inseam_cm, 1),
    }


def _ladder(profile: Profile) -> list[tuple[str, Decimal, str]]:
    """Body landmarks as (name, height from floor in cm, label), lowest first, with the floor."""
    ladder: list[tuple[str, Decimal, str]] = [("floor", Decimal(0), "the floor")]
    for name, fraction in reversed(ANCHOR_FRACTIONS):
        ladder.append((name, profile.height_cm * fraction, ANCHOR_LABEL[name]))
    return ladder


def _describe_height(hem_height: Decimal, profile: Profile) -> tuple[str, list[str] | None, bool]:
    """Describe a height from the floor against the body landmarks (where, between, on_body)."""
    height = profile.height_cm
    if hem_height < 0:
        distance = _round(-hem_height, 1)
        amount = _num(distance) if distance else "<0.1"
        return f"{amount} cm below the floor", None, False
    if hem_height > height:
        return f"{_num(_round(hem_height - height, 1))} cm above the top of the head", None, False
    ladder = _ladder(profile)
    # nearest landmark; ties go to the lower landmark (ladder order)
    nearest = min(range(len(ladder)), key=lambda i: (abs(ladder[i][1] - hem_height), i))
    name, value, label = ladder[nearest]
    gap = abs(hem_height - value)
    if gap <= NEAR_CM:
        where = f"at {label}"
    elif hem_height > value:
        where = f"{_num(_round(gap, 1))} cm above {label}"
    else:
        where = f"{_num(_round(gap, 1))} cm below {label}"
    between: list[str] | None = None
    for low, high in zip(ladder, ladder[1:]):
        if low[1] <= hem_height <= high[1]:
            between = [low[0], high[0]]
            break
    return where, between, True


def _describe_cuff(cuff_height: Decimal, wrist_height: Decimal, profile: Profile) -> tuple[str, Decimal, bool]:
    delta = cuff_height - wrist_height
    gap = abs(delta)
    if gap <= NEAR_CM:
        where = "at wrist level"
    elif delta > 0:
        where = f"{_num(_round(gap, 1))} cm above wrist level"
    else:
        where = f"{_num(_round(gap, 1))} cm below wrist level"
    on_body = Decimal(0) <= cuff_height <= profile.height_cm
    return where, delta, on_body


def _edge_line_x(profile: Profile, frame: Frame) -> tuple[Decimal, Decimal]:
    """Left and right x of the drawn hem line: the centre line ± half the shoulder width."""
    with localcontext(_WIDE):
        denominator = Decimal(2) * profile.height_cm
        span = profile.shoulder_cm * frame.body_span_px
        middle = frame.center_x_px * denominator
        return (middle - span) / denominator, (middle + span) / denominator


def _place_on_frame(hem_height: Decimal, profile: Profile, frame: Frame) -> dict[str, Any]:
    """Convert a height from the floor (cm) into screen_y and a pixel row on the frame.

    The edge is the horizontal line drawn across the body at that row, so it is inside the
    frame only when the whole line is visible: the row within 0..height_px and both ends
    within 0..width_px. Frame edges count as inside; the decision uses unrounded values.
    """
    span = Decimal(frame.body_span_px)
    with localcontext(_WIDE):
        height = profile.height_cm
        screen_y = (height - hem_height) / height
        # A rounded repeating quotient can put a boundary point just outside.
        y_numerator = frame.floor_y_px * height - hem_height * span
        y_px = y_numerator / height
        bottom = frame.height_px * height
    left_x, right_x = _edge_line_x(profile, frame)
    clipped: list[str] = []
    if y_numerator < 0:
        clipped.append("top")
    elif y_numerator > bottom:
        clipped.append("bottom")
    if left_x < 0:
        clipped.append("left")
    if right_x > frame.width_px:
        clipped.append("right")
    return {"screen_y": screen_y, "y_px": y_px, "inside": not clipped, "clipped": clipped}


def _edge_record(
    kind: str,
    label: str,
    measurement: Decimal,
    reference: str,
    hem_height: Decimal,
    where: str,
    between: list[str] | None,
    on_body: bool,
    profile: Profile,
    frame: Frame,
) -> dict[str, Any]:
    placed = _place_on_frame(hem_height, profile, frame)
    return {
        "edge": kind,
        "label": label,
        "measurement_cm": _out(measurement, 1),
        "reference": reference,
        "height_from_floor_cm": _out(hem_height, 1),
        "where": where,
        "between": between,
        "on_body": on_body,
        "screen_y": _out(placed["screen_y"], 4),
        "y_px": _out(placed["y_px"], 1),
        "inside": placed["inside"],
        "clipped": list(placed["clipped"]),
    }


def _edges_for(profile: Profile, frame: Frame, row: GarmentRow) -> list[dict[str, Any]]:
    """Every edge a garment row defines, placed on one profile and one frame."""
    height = profile.height_cm
    edges: list[dict[str, Any]] = []
    with localcontext(_WIDE):
        shoulder = height * SHOULDER_FRACTION
        wrist = shoulder - profile.arm_cm
        if row.length_cm is not None:
            # length_cm runs from the shoulder line straight down the body.
            hem = shoulder - row.length_cm
            where, between, on_body = _describe_height(hem, profile)
            edges.append(
                _edge_record(
                    "hem", "hem", row.length_cm, "shoulder line", hem, where, between, on_body, profile, frame
                )
            )
        if row.sleeve_cm is not None:
            cuff = shoulder - row.sleeve_cm
            where, delta, on_body = _describe_cuff(cuff, wrist, profile)
            record = _edge_record(
                "cuff", "sleeve cuff", row.sleeve_cm, "shoulder line", cuff, where, None, on_body, profile, frame
            )
            record["vs_wrist_cm"] = _out(delta, 1)
            edges.append(record)
        if row.inseam_cm is not None:
            # The crotch sits at the body inside-leg height; the leg hangs down from there.
            leg = profile.inseam_cm - row.inseam_cm
            where, between, on_body = _describe_height(leg, profile)
            edges.append(
                _edge_record(
                    "leg",
                    "trouser leg hem",
                    row.inseam_cm,
                    "crotch",
                    leg,
                    where,
                    between,
                    on_body,
                    profile,
                    frame,
                )
            )
    return edges


def build_edges(
    profiles: list[Profile],
    frames: list[Frame],
    rows: list[GarmentRow],
    profile_key: str,
    garment_key: str,
    frame_key: str,
    size_key: str | None = None,
) -> dict[str, Any]:
    profile = _find_profile(profiles, profile_key)
    frame = _find_frame(frames, frame_key)
    row = _select_size(_garment_sizes(rows, garment_key), size_key)
    with localcontext(_WIDE):
        px_per_cm = Decimal(frame.body_span_px) / profile.height_cm
    left, right = _edge_line_x(profile, frame)
    return {
        "profile": _public_profile(profile),
        "frame": _public_frame(frame),
        "garment": _public_garment(row),
        "px_per_cm": _out(px_per_cm, 2),
        "line_x_px": {"left": _out(left, 1), "right": _out(right, 1)},
        "edges": _edges_for(profile, frame, row),
    }


# --------------------------------------------------------------------------- #
# Other commands
# --------------------------------------------------------------------------- #
def build_profiles(profiles: list[Profile]) -> dict[str, Any]:
    return {"profiles": [_public_profile(p) for p in profiles]}


def build_frames(frames: list[Frame]) -> dict[str, Any]:
    return {"frames": [_public_frame(f) for f in frames]}


def build_garments(rows: list[GarmentRow]) -> dict[str, Any]:
    return {"garments": [_public_garment(r) for r in rows]}


def build_summary(profiles: list[Profile], frames: list[Frame], rows: list[GarmentRow]) -> dict[str, Any]:
    """Count every profile x garment size x frame placement (all rows, no sampling)."""
    per_edge: dict[str, dict[str, int]] = {
        kind: {"total": 0, "clipped": 0, "off_body": 0} for kind in EDGE_KINDS
    }
    per_frame: list[dict[str, Any]] = [
        {"frame_id": f.frame_id, "frame_name": f.frame_name, "edges": 0, "inside": 0} for f in frames
    ]
    placements = 0
    for profile in profiles:
        for frame, frame_count in zip(frames, per_frame):
            for row in rows:
                placements += 1
                for edge in _edges_for(profile, frame, row):
                    counts = per_edge[edge["edge"]]
                    counts["total"] += 1
                    frame_count["edges"] += 1
                    if edge["inside"]:
                        frame_count["inside"] += 1
                    else:
                        counts["clipped"] += 1
                    if not edge["on_body"]:
                        counts["off_body"] += 1
    total_edges = sum(c["total"] for c in per_edge.values())
    inside = sum(c["inside"] for c in per_frame)
    clipped = total_edges - inside
    off_body = sum(c["off_body"] for c in per_edge.values())
    pct = _out(Decimal(inside) * 100 / Decimal(total_edges), 1) if total_edges else 0.0
    tightest = min(per_frame, key=lambda c: (c["inside"] / c["edges"] if c["edges"] else 1.0, c["frame_id"]))
    return {
        "placements": placements,
        "profiles": len(profiles),
        "frames": len(frames),
        "garment_sizes": len(rows),
        "edges": total_edges,
        "inside": inside,
        "clipped": clipped,
        "inside_pct": pct,
        "off_body": off_body,
        "per_edge": per_edge,
        "per_frame": per_frame,
        "tightest_frame": tightest,
    }


# --------------------------------------------------------------------------- #
# SVG
# --------------------------------------------------------------------------- #
def _svg_coord(value: Any) -> str:
    """Format a coordinate to 0.1 px, rounded half up (never float formatting or "-0.0")."""
    if not isinstance(value, Decimal):
        if isinstance(value, bool):
            raise TypeError("SVG coordinates must be numbers, not booleans")
        value = Decimal(str(value))
    return _fixed(value, 1)


def _svg_label(value: Any) -> str:
    """Format a cm measurement to 0.1 cm, rounded half up, for an SVG label."""
    if not isinstance(value, Decimal):
        if isinstance(value, bool):
            raise TypeError("SVG measurements must be numbers, not booleans")
        value = Decimal(str(value))
    return _num(_round(value, 1))


def _exact(value: Any) -> Decimal:
    """Recover the exact decimal a JSON number was written from."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise TypeError("SVG values must be numbers, not booleans")
    return Decimal(str(value))


def _label_layout(
    frame: dict[str, Any], left: Decimal, right: Decimal, edges: list[dict[str, Any]]
) -> list[str]:
    """Fit the captions without changing the measured lines or their centre dots."""
    width, height = frame["width_px"], frame["height_px"]
    texts = []
    for edge in edges:
        cm = _svg_label(edge["height_from_floor_cm"])
        prefix = ""
        if "top" in edge["clipped"]:
            prefix = "Above frame | "
        elif "bottom" in edge["clipped"]:
            prefix = "Below frame | "
        texts.append(f"{prefix}{edge['label']} {cm} cm — {edge['where']}")

    # Use the wider margin. Reserve a conservative advance per glyph for the
    # English captions. On narrow frames centre them in a separate band.
    padding = min(8, width / 20, height / 20)
    prefer_right = width - right >= left - Decimal("0.1")
    margin = width - right if prefer_right else left
    available = margin - LABEL_OFFSET - Decimal(str(padding))
    units = 0.60 * max(map(len, texts))
    centred = float(available) < 12 * units
    if centred:
        x, anchor = Decimal(width) / 2, "middle"
        room = width - 2 * padding
    elif prefer_right:
        x, anchor = right + LABEL_OFFSET, "start"
        room = float(available)
    else:
        x, anchor = left - LABEL_OFFSET, "end"
        room = float(available)

    size = min(FONT_SIZE, room / units, (height - 2 * padding) / (1.4 * len(edges)))
    spacing = 1.35 * size
    first = padding + size
    last = height - padding - 0.35 * size
    order = sorted(range(len(edges)), key=lambda i: edges[i]["y_px"])
    baselines = [0.0] * len(edges)
    if centred:
        top_gap = edges[order[0]]["y_px"]
        bottom_gap = height - edges[order[-1]]["y_px"]
        start = first if top_gap >= bottom_gap else last - spacing * (len(edges) - 1)
        for rank, i in enumerate(order):
            baselines[i] = start + rank * spacing
    else:
        for rank, i in enumerate(order):
            # Leave enough space below this line for every subsequent caption.
            limit = last - spacing * (len(edges) - rank - 1)
            baselines[i] = min(limit, max(first, edges[i]["y_px"]))
            first = baselines[i] + spacing

    return [
        f'    <text id="label-{edge["edge"]}" x="{_svg_coord(x)}" y="{_svg_coord(baselines[i])}" '
        f'text-anchor="{anchor}" font-size="{size:.3f}">{escape(texts[i])}</text>'
        for i, edge in enumerate(edges)
    ]


def build_svg(payload: dict[str, Any]) -> str:
    """Build a standalone SVG with one horizontal line per garment edge."""
    profile = payload["profile"]
    frame = payload["frame"]
    garment = payload["garment"]
    width = frame["width_px"]
    height = frame["height_px"]
    centre = _exact(frame["center_x_px"])
    if "line_x_px" in payload:
        left_x = _exact(payload["line_x_px"]["left"])
        right_x = _exact(payload["line_x_px"]["right"])
    else:
        # Legacy v0.1.0 payloads only stored display-rounded measurements.
        height_cm = _exact(profile["height_cm"])
        if height_cm <= 0:
            raise HemDataError("Cannot reconstruct the line from a rounded zero height")
        with localcontext(_WIDE):
            half = _exact(profile["shoulder_cm"]) * frame["body_span_px"] / (2 * height_cm)
            left_x, right_x = centre - half, centre + half
    title = (
        f"MirrorHem — {profile['profile_name']} ({profile['profile_id']}) wearing "
        f"{garment['garment_name']} size {garment['size']} on "
        f"{frame['frame_name']} ({frame['frame_id']}) — estimated placement"
    )
    lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        f"  <title>{escape(title)}</title>",
        f'  <g id="edges" stroke="{HEM_COLOUR}" stroke-width="{STROKE_WIDTH}" stroke-dasharray="{DASH}">',
    ]
    for edge in payload["edges"]:
        y = _svg_coord(_exact(edge["y_px"]))
        lines.append(
            f'    <line id="edge-{edge["edge"]}" x1="{_svg_coord(left_x)}" y1="{y}" '
            f'x2="{_svg_coord(right_x)}" y2="{y}"/>'
        )
    lines.append("  </g>")
    lines.append(f'  <g id="points" fill="{HEM_COLOUR}">')
    for edge in payload["edges"]:
        lines.append(
            f'    <circle id="dot-{edge["edge"]}" cx="{_svg_coord(centre)}" '
            f'cy="{_svg_coord(_exact(edge["y_px"]))}" r="{DOT_RADIUS}"/>'
        )
    lines.append("  </g>")
    lines.append(
        f'  <g id="labels" font-family="sans-serif" font-size="{FONT_SIZE}" fill="{HEM_COLOUR}">'
    )
    lines.extend(_label_layout(frame, left_x, right_x, payload["edges"]))
    lines.append("  </g>")
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# Text rendering
# --------------------------------------------------------------------------- #
def _plain(value: Any) -> str:
    """Format a JSON number without a pointless trailing .0."""
    return _num(_exact(value))


def render_text(command: str, payload: Any) -> str:
    if command == "profiles":
        return "\n".join(
            f"{p['profile_id']} {p['profile_name']}: height={_plain(p['height_cm'])} cm, "
            f"shoulder={_plain(p['shoulder_cm'])}, arm={_plain(p['arm_cm'])}, inseam={_plain(p['inseam_cm'])}"
            for p in payload["profiles"]
        )
    if command == "frames":
        return "\n".join(
            f"{f['frame_id']} {f['frame_name']}: {f['width_px']}×{f['height_px']} px, "
            f"body span {f['body_span_px']} px"
            for f in payload["frames"]
        )
    if command == "garments":
        lines = []
        for g in payload["garments"]:
            parts = []
            if g["length_cm"] is not None:
                parts.append(f"length {_plain(g['length_cm'])} cm")
            if g["sleeve_cm"] is not None:
                parts.append(f"sleeve {_plain(g['sleeve_cm'])} cm")
            if g["inseam_cm"] is not None:
                parts.append(f"inseam {_plain(g['inseam_cm'])} cm")
            lines.append(
                f"{g['garment_id']} {g['garment_name']} [{g['garment_type']}] {g['size']}: " + ", ".join(parts)
            )
        return "\n".join(lines)
    if command == "summary":
        tight = payload["tightest_frame"]
        lines = [
            f"Placements: {payload['placements']} ({payload['profiles']} profiles × {payload['garment_sizes']} "
            f"garment sizes × {payload['frames']} frames) | Edges: {payload['edges']} | "
            f"Inside frame: {payload['inside']} ({payload['inside_pct']:.1f}%) | Clipped: {payload['clipped']}",
            f"Edges falling off the body: {payload['off_body']}",
        ]
        for kind in EDGE_KINDS:
            counts = payload["per_edge"][kind]
            lines.append(
                f"  {kind:<5} edges {counts['total']}: clipped {counts['clipped']}, off the body {counts['off_body']}"
            )
        lines.append(
            f"Tightest frame: {tight['frame_id']} ({tight['frame_name']}) — "
            f"{tight['inside']} of {tight['edges']} edges inside"
        )
        return "\n".join(lines)
    if command in ("edges", "svg"):
        profile = payload["profile"]
        frame = payload["frame"]
        garment = payload["garment"]
        lines = [
            f"{profile['profile_name']} ({profile['profile_id']}) wearing {garment['garment_name']} "
            f"({garment['garment_id']}) size {garment['size']} on {frame['frame_name']} ({frame['frame_id']}) — "
            f"{payload['px_per_cm']:.2f} px/cm",
        ]
        for edge in payload["edges"]:
            status = "inside" if edge["inside"] else "clipped " + ", ".join(edge["clipped"])
            floor_cm = _exact(edge["height_from_floor_cm"])
            if floor_cm == 0 and not edge["on_body"]:
                height_text = "  <0.1 cm below the floor"
            elif floor_cm < 0:
                height_text = f"{_plain(-floor_cm):>6} cm below the floor"
            else:
                height_text = f"{_plain(floor_cm):>6} cm from the floor"
            lines.append(
                f"  {edge['label']:<16} {height_text}  "
                f"({_plain(edge['measurement_cm'])} cm from {edge['reference']})  "
                f"screen_y {edge['screen_y']:.4f}  y {edge['y_px']:>8.1f} px  {status}"
            )
            lines.append(f"      {edge['where']}")
        return "\n".join(lines)
    return ""


# --------------------------------------------------------------------------- #
# Command line
# --------------------------------------------------------------------------- #
def _env_data_folder() -> Path | None:
    """Folder holding the CSVs named by MIRROR_HEM_DATA_DIR, or None when unset or invalid."""
    env_dir = os.environ.get("MIRROR_HEM_DATA_DIR", "").strip()
    if not env_dir:
        return None
    candidate = Path(env_dir)
    if (candidate / "data" / "garments.csv").is_file():
        return candidate / "data"
    if (candidate / "garments.csv").is_file():
        return candidate
    return None


def default_data_dir(script_dir: Path, cwd: Path | None = None) -> Path:
    """Folder that holds garments.csv, body_profiles.csv and frames.csv."""
    env_folder = _env_data_folder()
    if env_folder is not None:
        return env_folder
    here = cwd if cwd is not None else Path.cwd()
    # Installed wheels use their own package name, avoiding a shared data/
    # directory inside site-packages. Preserve the local project override.
    packaged = script_dir / "mirror_hem_data"
    if (packaged / "garments.csv").is_file():
        if (here / "data" / "garments.csv").is_file():
            return here / "data"
        return packaged
    for root in (script_dir, here):
        if (root / "data" / "garments.csv").is_file():
            return root / "data"
    return script_dir / "data"


def _add_common_options(parser: argparse.ArgumentParser, default_dir: Path, *, top_level: bool) -> None:
    hidden_default = argparse.SUPPRESS
    parser.add_argument(
        "--profiles",
        type=Path,
        default=default_dir / "body_profiles.csv" if top_level else hidden_default,
        help="Path to body_profiles.csv",
    )
    parser.add_argument(
        "--frames",
        type=Path,
        default=default_dir / "frames.csv" if top_level else hidden_default,
        help="Path to frames.csv",
    )
    parser.add_argument(
        "--garments",
        type=Path,
        default=default_dir / "garments.csv" if top_level else hidden_default,
        help="Path to garments.csv",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        default=False if top_level else hidden_default,
        help="Output machine-readable JSON",
    )


def build_parser(default_dir: Path) -> argparse.ArgumentParser:
    parser = HemArgumentParser(
        prog="mirror_hem.py",
        description="Place garment hems and cuffs on a synthetic body and a described photo frame.",
    )
    _add_common_options(parser, default_dir, top_level=True)
    common = argparse.ArgumentParser(add_help=False)
    _add_common_options(common, default_dir, top_level=False)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("summary", parents=[common], help="Totals over every placement")
    subparsers.add_parser("profiles", parents=[common], help="List the synthetic body profiles")
    subparsers.add_parser("frames", parents=[common], help="List the synthetic photo frames")
    subparsers.add_parser("garments", parents=[common], help="List the synthetic garment lengths")
    edges = subparsers.add_parser(
        "edges", parents=[common], help="Where each garment edge falls on the body and on the frame"
    )
    edges.add_argument("profile", help="Profile ID or name, e.g. BP_01 or Ava")
    edges.add_argument("garment", help="Garment ID or name, e.g. G01 or \"linen shirt\"")
    edges.add_argument("frame", help="Frame ID or name, e.g. FR_01")
    edges.add_argument("--size", default=None, help="Size label, e.g. M; default is the middle listed size")
    svg = subparsers.add_parser("svg", parents=[common], help="Write a standalone SVG with the garment edges")
    svg.add_argument("profile", help="Profile ID or name")
    svg.add_argument("garment", help="Garment ID or name")
    svg.add_argument("frame", help="Frame ID or name")
    svg.add_argument("--size", default=None, help="Size label; default is the middle listed size")
    svg.add_argument("--out", type=Path, default=None, help="Write the SVG to this file instead of stdout")
    return parser


def _write_svg(path: Path, document: str, inputs: tuple[Path, ...]) -> None:
    """Refuse collisions with source files, then replace the output in one step."""
    pending = None
    try:
        if path.exists():
            if any(path.samefile(source) for source in (*inputs, Path(__file__))):
                raise HemDataError(f"{path}: output would overwrite an input file or the program")
            if not path.is_file() or path.suffix.lower() != ".svg":
                raise HemDataError(f"{path}: cannot write file (only existing .svg files can be replaced)")
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
        ) as handle:
            pending = Path(handle.name)
            handle.write(document)
        pending.replace(path)
        pending = None
    except OSError as exc:
        raise HemDataError(f"{path}: cannot write file ({exc})") from exc
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    script_dir = Path(__file__).resolve().parent
    parser = build_parser(default_data_dir(script_dir))
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # --help (0) or usage error (1, set by HemArgumentParser)
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    try:
        if args.command == "profiles":
            payload: Any = build_profiles(load_profiles(args.profiles))
        elif args.command == "frames":
            payload = build_frames(load_frames(args.frames))
        elif args.command == "garments":
            payload = build_garments(load_garments(args.garments))
        else:
            profiles = load_profiles(args.profiles)
            frames = load_frames(args.frames)
            rows = load_garments(args.garments)
            if args.command == "summary":
                payload = build_summary(profiles, frames, rows)
            else:
                payload = build_edges(profiles, frames, rows, args.profile, args.garment, args.frame, args.size)
                if args.command == "svg":
                    document = build_svg(payload)
                    output_path: str | None = None
                    if args.out is not None:
                        _write_svg(args.out, document, (args.profiles, args.frames, args.garments))
                        output_path = str(args.out)
                    payload = {**payload, "svg": document, "output_path": output_path}
    except HemDataError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_DATA_ERROR
    if args.as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return EXIT_OK
    if args.command == "svg":
        if payload["output_path"] is not None:
            frame = payload["frame"]
            print(
                f"Wrote garment edges: {payload['output_path']} ({frame['width_px']}×{frame['height_px']} px, "
                f"{len(payload['edges'])} edges)"
            )
        else:
            print(payload["svg"], end="")
        return EXIT_OK
    print(render_text(args.command, payload))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
