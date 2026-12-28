"""Page-level metric configuration for layout."""

from __future__ import annotations

import os
from pathlib import Path

from octopus.normalization.types import ScoreModel

from .layout_types import PageMetrics
from .score_meter import opening_meter

_DEFAULT_METRICS = PageMetrics()
DEFAULT_PAGE_WIDTH = _DEFAULT_METRICS.width
DEFAULT_PAGE_HEIGHT = _DEFAULT_METRICS.height
_FOOTER_POSITIONS = ("left", "center", "right", "top_left", "top_center", "top_right")
_PAGE_NUMBER_POSITIONS = (*_FOOTER_POSITIONS, "null")

_PAGE_SIZES = {
    "A4": (DEFAULT_PAGE_WIDTH, DEFAULT_PAGE_HEIGHT),
    "A5": (840, 1193),
}
_MAX_FONT_SIZE = 256
_MAX_FOOTNOTE_LENGTH = 24
_MAX_VERTICAL_SPACING = 512

# (config key, metric field, minimum, maximum kind); margins precede body headroom.
_INT_FIELDS = (
    ("margin_top", "margin_top", 0, "height"),
    ("margin_bottom", "margin_bottom", 0, "height"),
    ("margin_left", "margin_left", 0, "width"),
    ("margin_right", "margin_right", 0, "width"),
    ("body_margin_top", "body_margin_top", 0, "available"),
    ("biaoti_size", "title_size", 1, "font"),
    ("fubiaoti_size", "subtitle_size", 1, "font"),
    ("geci_size", "lyric_size", 1, "font"),
    ("shuzi_size", "note_size", 1, "font"),
    ("height_quci", "height_quci", 0, "spacing"),
    ("height_cici", "height_cici", 0, "spacing"),
    ("height_ciqu", "height_ciqu", 0, "spacing"),
    ("height_shengbu", "height_shengbu", 0, "spacing"),
)


def _read_product_version() -> str:
    configured = os.environ.get("OCTOPUS_PRODUCT_VERSION", "").strip()
    if configured:
        return configured
    version_file = Path(__file__).resolve().parents[4] / "VERSION"
    try:
        return version_file.read_text(encoding="utf-8").strip() or "development"
    except OSError:
        return "development"


_PRODUCT_VERSION = _read_product_version()


def _config_int(
    page_config: dict[str, object],
    key: str,
    default: int,
    *,
    minimum: int,
    maximum: int,
) -> int:
    value = page_config.get(key, default)
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return parsed if minimum <= parsed <= maximum else default


def _text(page_config: dict[str, object], key: str, field: str) -> str:
    return str(page_config.get(key, getattr(_DEFAULT_METRICS, field)))


def _footer_text(page_config: dict[str, object]) -> str:
    text = page_config.get("footer_credit_text", _DEFAULT_METRICS.footer_credit_text)
    if not isinstance(text, str):
        return _DEFAULT_METRICS.footer_credit_text
    text = text.replace("{{VERSION}}", _PRODUCT_VERSION)
    words = text.split(maxsplit=_MAX_FOOTNOTE_LENGTH)[:_MAX_FOOTNOTE_LENGTH]
    return " ".join(words)[:_MAX_FOOTNOTE_LENGTH].rstrip()


def page_metrics(model: ScoreModel) -> PageMetrics:
    page_config = model.page_config
    page_name = str(page_config.get("page", "A4")).upper()
    width, height = _PAGE_SIZES.get(page_name, (DEFAULT_PAGE_WIDTH, DEFAULT_PAGE_HEIGHT))
    bounds = {
        "width": width - 1,
        "height": height - 1,
        "font": _MAX_FONT_SIZE,
        "spacing": _MAX_VERTICAL_SPACING,
    }
    values: dict[str, int] = {}
    for key, field, minimum, bound in _INT_FIELDS:
        if bound == "available":
            bounds[bound] = height - values["margin_top"] - values["margin_bottom"]
        values[field] = _config_int(
            page_config, key, getattr(_DEFAULT_METRICS, field),
            minimum=minimum, maximum=bounds[bound],
        )
        if field == "margin_right":
            if values["margin_top"] + values["margin_bottom"] >= height:
                values["margin_top"] = _DEFAULT_METRICS.margin_top
                values["margin_bottom"] = _DEFAULT_METRICS.margin_bottom
            if values["margin_left"] + values["margin_right"] >= width:
                values["margin_left"] = _DEFAULT_METRICS.margin_left
                values["margin_right"] = _DEFAULT_METRICS.margin_right
    footer_position = page_config.get("footer_credit_position")
    number_position = page_config.get("footer_page_number_position")
    note_font_config = _text(page_config, "shuzi_font", "note_font")
    return PageMetrics(
        width=width,
        height=height,
        **values,
        title_font=_text(page_config, "biaoti_font", "title_font"),
        note_font={"regular": "a", "italic": "c", "bold": "b"}.get(
            note_font_config.casefold(), note_font_config
        ),
        lyric_font=_text(page_config, "geci_font", "lyric_font"),
        subtitle_font=str(page_config.get(
            "fubiaoti_font", _text(page_config, "biaoti_font", "title_font")
        )),
        footer_credit=page_config.get("footer_credit") is True,
        footer_credit_text=_footer_text(page_config),
        footer_credit_position=footer_position
        if footer_position in _FOOTER_POSITIONS
        else _DEFAULT_METRICS.footer_credit_position,
        footer_page_number=_text(page_config, "footer_page_number", "footer_page_number"),
        footer_page_number_position=number_position
        if number_position in _PAGE_NUMBER_POSITIONS
        else _DEFAULT_METRICS.footer_page_number_position,
        lianyinxian_type=_text(page_config, "lianyinxian_type", "lianyinxian_type").strip(),
        time_sig=opening_meter(model)[1],
    )
