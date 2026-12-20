"""Load packaged glyph definitions and map normalized events to glyph IDs."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from functools import cache
from pathlib import Path
from typing import Any

from ...parser.ast import MusicTokenKind

# Assets live at the octopus package root (octopus/assets/glyphs) — this
# module sits two levels below it now that the render kernel is in core/.
_GLYPH_DIR = Path(__file__).parent.parent.parent / "assets" / "glyphs"
_GLYPH_CACHE: dict[str, str] = {}
_SMALL_NOTE_GLYPH = re.compile(r"shuzi_([abc])_bian_([0-9x])")


@cache
def _load_registry() -> dict[str, str]:
    registry: dict[str, str] = json.loads((_GLYPH_DIR / "registry.json").read_text("utf-8"))
    return registry


def _replace_final_self_closing_tag(xml: str, replacement: str) -> str:
    """Replace only the FINAL ``/>`` (a blanket replace would corrupt any other
    leaf tags the asset may gain)."""
    index = xml.rfind("/>")
    if index == -1:
        return xml
    return xml[:index] + replacement


def load_glyph(glyph_id: str) -> str | None:
    if glyph_id in _GLYPH_CACHE:
        return _GLYPH_CACHE[glyph_id]
    if glyph_id not in _load_registry():
        xml = _missing_note_glyph(glyph_id)
        if xml is not None:
            _GLYPH_CACHE[glyph_id] = xml
        return xml
    svg_path = _GLYPH_DIR / f"{glyph_id}.svg"
    if not svg_path.exists():
        return None
    xml = svg_path.read_text(encoding="utf-8")
    # Glyph assets are serialized as compact legacy fragments.  Normalize
    # the optional whitespace before self-closing tags at the asset boundary;
    # page-level background elements retain their separate serializer rule.
    xml = re.sub(r"\s+/>", "/>", xml)
    if glyph_id == "shuzi_null":
        # The null glyph is a bare self-closing <g>; the reference emits it as
        # an explicit empty group: ``/>`` becomes ``></g>`` (the opening tag's
        # closing ``>`` must survive — dropping it breaks the page XML).
        xml = _replace_final_self_closing_tag(xml, "></g>")
    _GLYPH_CACHE[glyph_id] = xml
    return xml


def _missing_note_glyph(glyph_id: str) -> str | None:
    """Complete digit families from packaged outlines without changing existing assets."""
    if re.fullmatch(r"shuzi_[abc]_x", glyph_id):
        # JPS 9 is the rhythm cross, distinct from a numeric meter digit 9.
        style = glyph_id.split("_")[1]
        slant = ' transform="skewX(-12)"' if style == "c" else ""
        weight = "3" if style == "b" else "2"
        return (
            f'<g id="{glyph_id}"><path d="M-5,-8 L5,8 M5,-8 L-5,8" '
            f'fill="none" stroke="#1b1b1b" stroke-width="{weight}"{slant}/></g>'
        )
    if glyph_id in {"shuzi_a_0", "shuzi_c_0"}:
        # Use the catalog's regular rest when a style has no separate rest
        # outline. It also supplies that style's reduced BZ rest.
        source = load_glyph("shuzi_b_0")
        if source is None:
            return None
        return source.replace('id="shuzi_b_0"', f'id="{glyph_id}"', 1)
    match = _SMALL_NOTE_GLYPH.fullmatch(glyph_id)
    if match is None:
        return None
    style, digit = match.groups()
    source = load_glyph(f"shuzi_{style}_{digit}") or load_glyph(f"shuzi_b_{digit}")
    if source is None:
        # 8 and 9 are meter digits, with only reduced outlines in the catalog.
        if style != "b" and (source := load_glyph(f"shuzi_b_bian_{digit}")) is not None:
            return source.replace(f'id="shuzi_b_bian_{digit}"', f'id="{glyph_id}"', 1)
        return None
    outline = ET.fromstring(source)
    outline.attrib.pop("id", None)
    for child in list(outline):
        if child.tag == "rect" and child.attrib.get("fill") in {"#ffffff", "white"}:
            # Ordinary notes have an opaque erasing box; small BZ notes must
            # leave neighboring accompaniment symbols and underlines visible.
            outline.remove(child)
    reduced = ET.Element("g", {"id": glyph_id, "transform": "scale(0.8)"})
    reduced.append(outline)
    return re.sub(r"\s+/>", "/>", ET.tostring(reduced, encoding="unicode"))


def load_all_glyphs() -> dict[str, str]:
    digits = (
        f"shuzi_{style}_{size}{digit}"
        for style in "abc" for digit in "0123456789x" for size in ("", "bian_")
    )
    names = dict.fromkeys((*_load_registry(), *digits))
    return {gid: xml for gid in names if (xml := load_glyph(gid)) is not None}


def note_glyph_id(pitch: int, font_style: str = "b") -> str:
    return f"shuzi_{font_style}_{'x' if pitch == 9 else pitch}"


def barline_glyph_id(code: str, source_code: str | None = None) -> str:
    # Span openers can produce `|(*`; keep the source `|*` hidden in that case.
    if source_code == "|*":
        return "xiaojiexian_weibu"
    return {
        "|n": "xiaojiexian_none",
        "|w": "xiaojiexian_weibu",
        "|s": "xiaojiexian_shuangxian",
        "|l": "xunhuan_zuoyou",
        "|z": "xunhuan_zuo",
        "|y": "xunhuan_you",
        "|j": "jieshufu",
    }.get(code[:2], "xiaojiexian")


def event_to_glyph_id(
    kind: MusicTokenKind,
    pitch: int | None,
    code: str,
    font_style: str = "b",
    source_code: str | None = None,
) -> str | None:
    if kind == MusicTokenKind.HIDDEN_REST:
        return "shuzi_null"
    if kind in {MusicTokenKind.NOTE, MusicTokenKind.REST, MusicTokenKind.RHYTHM_NOTE}:
        p = pitch if pitch is not None else 0
        return note_glyph_id(p, font_style)
    if kind == MusicTokenKind.BARLINE:
        return barline_glyph_id(code, source_code)
    if kind == MusicTokenKind.EXTENSION:
        return "yanyinfu"
    return None


DECORATION_GLYPH_MAP: dict[str, str] = {
    **{key: f"lidu_{key}" for key in (
        "mp", "mf", "f", "p", "ff", "fff", "pp", "ppp", "rit", "dim", "cresc", "sf", "fp", "sfp",
    )},
    "tempo": "lidu_atempo",
    "atempo": "lidu_atempo",
    "a tempo": "lidu_atempo",
    "yc": "yanchang",
    "hs": "xiaojiexian_hs",
    "ds": "xiaojiexian_ds",
    "ty": "xiaojiexian_ty",
    "sby": "boyinfu_shang1",
    "sby+": "boyinfu_shang2",
    "xby": "boyinfu_xia1",
    "xby+": "boyinfu_xia2",
    "cy": "changyinfu1",
    "cy+": "changyinfu2",
    "zy": "zhongyinfu",
    "dy": "dunyinfu",
    "hx": "huxifu",
    "shy": "huayin_shang",
    "xhy": "huayin_xia",
    "bc": "baochifu",
    "fine": "xiaojiexian_fine",
    "dc": "xiaojiexian_dc",
}

ACCIDENTAL_GLYPH_MAP: dict[str, str] = {
    "#": "bianyinfu_sheng",
    "$": "bianyinfu_jiang",
    "b": "bianyinfu_jiang",
    "=": "bianyinfu_huanyuan",
}


def get_decoration_glyph(decoration: str) -> str | None:
    base = decoration.lstrip("&")
    return DECORATION_GLYPH_MAP.get(base)


def get_accidental_glyph(accidental: str) -> str | None:
    return ACCIDENTAL_GLYPH_MAP.get(accidental)


def get_key_glyphs(key_value: str) -> list[dict[str, Any]]:
    key_value = key_value.strip()
    if not key_value:
        return []
    items: list[dict[str, Any]] = [{"glyph": "diaohao_fu", "offset_x": 0}]
    accidental = ""
    # A lone b is the letter B. A trailing b on a letter is a flat, like $.
    if key_value[-1] in "$#" or (len(key_value) > 1 and key_value.endswith("b")):
        key_value, accidental = key_value[:-1], key_value[-1]
    if not key_value:
        return items  # a bare accidental carries no letter glyph
    if key_value.startswith("b") and len(key_value) > 1:
        accidental = "$"
        letter = key_value[1:].lower()
    elif key_value.startswith("#"):
        letter = key_value[1:].upper()
    else:
        letter = key_value[0].upper()
    if accidental:
        items.append({"glyph": ACCIDENTAL_GLYPH_MAP[accidental], "offset_x": 45})
    if letter:
        items.append({
            "glyph": f"diaohao_zimu_{letter.lower()}", "offset_x": 45 if accidental else 40,
            "data-diaohao": True,
        })
    return items


def get_time_signature_glyphs(time_sig: str, font_style: str = "b") -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for meter_index, meter in enumerate(time_sig.split()):
        parts = meter.split("/")
        if len(parts) != 2:
            continue
        offset_base = meter_index * 27
        items.append({"glyph": "paihao_xian", "offset_x": offset_base})
        for digits, flag in zip(parts, ("is_numerator", "is_denominator"), strict=True):
            for i, digit in enumerate(digits):
                if digit.isdigit():
                    x = offset_base + 10 + (i - (len(digits) - 1) / 2) * 9
                    items.append({
                        "glyph": f"shuzi_{font_style}_bian_{digit}",
                        "offset_x": int(x) if x.is_integer() else x,
                        flag: True,
                    })
    return items
