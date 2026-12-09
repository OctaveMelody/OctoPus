"""PDF export for the 1.13.0 ``export.pdf`` op (protocol PROTOCOL.md §5).

Renders the requested document revision to standalone SVG pages through the
SAME pipeline as ``render`` (``_source_document`` identity +
``render_score_model_pages``), converts each page with svglib into a
reportlab drawing, and assembles one multi-page vector PDF. Text stays real
PDF text (selectable/printable). Release exports register pinned bundled TrueType
faces explicitly; reference exports use the shared system-font policy and svglib's font resolution.

Tool decision (2026-09-22, evidence in IMPLEMENTATION_PLAN.md): svglib +
reportlab over cairosvg — both render all corpus pages with equivalent
fidelity (median 0.06% pixel diff across 104 shared pages), but svglib is
pure wheels (no native system library), so the same code path works in the
DEB, AppImage, and Windows .exe bundles without vendoring libcairo; it also
tolerates the one upstream reference page whose ``code`` attribute carries
raw ``"`` bytes (strict-XML cairosvg rejects that page).

The svglib/reportlab imports are deliberately lazy (inside the functions), so
non-export operations do not load these export libraries. They remain required
installation dependencies in ``pyproject.toml`` and are included in release
workers. :func:`render_all_pages` is the shared
identity + render setup used by BOTH export formats (this module's PDF and
:mod:`octopus.export.jpg_export`'s JPG), so the two exporters cannot drift from
``render`` or from each other.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from octopus.export.svg import sanitize_export_svg_xml
from octopus.font_profile import apply_pdf_font_fallbacks, apply_svg_fonts, register_pdf_fonts


def render_all_pages(
    code: str,
    custom_code: str,
    page_config: dict[str, Any],
    name: str,
    source_key: str | None = None,
    display_name: str | None = None,
    fidelity_target: str | None = None,
) -> tuple[str, ...]:
    """Render EVERY page of the revision to standalone SVG strings.

    Shared by both export formats (PDF 1.13.0, JPG 1.14.0): one definition of
    the identity + render pipeline setup, so the two ops cannot drift from
    ``render`` or from each other. ``fidelity_target`` overrides the request's own
    ``page_config["fidelity_target"]`` entry (see :mod:`octopus.render.fidelity`).
    Raises ``ValueError`` when the code parses to zero pages; any pipeline exception
    propagates so the op handler can map it to a descriptive error.
    """
    # Lazy: keep non-export engine operations independent of export dependencies.
    from octopus.jps import JpsDocument, jps_key, repair_mojibake
    from octopus.model.model_normalize import normalize_document
    from octopus.parser.grammar import parse_document
    from octopus.render.svg import render_score_model_pages

    path = Path(name if name.lower().endswith(".jps") else f"{name}.jps")
    repaired_code, repaired = repair_mojibake(code)
    source = JpsDocument(
        path=path,
        key=source_key if source_key is not None else jps_key(path.name),
        code=repaired_code,
        original_code=code,
        custom_code=custom_code,
        page_config=dict(page_config),
        record={"name": display_name if display_name is not None else name},
        json_wrapped=True,
        encoding_repaired=repaired,
    )
    model = normalize_document(parse_document(source), source=source)
    pages = render_score_model_pages(
        model,
        None,
        fidelity_target=fidelity_target,
    )
    if not pages:
        raise ValueError("the document renders no pages — nothing to export")
    return tuple(apply_svg_fonts(page, page_config.get("_font_sources")) for page in pages)


def build_pdf(
    code: str,
    custom_code: str,
    page_config: dict[str, Any],
    name: str,
    source_key: str | None = None,
    display_name: str | None = None,
) -> tuple[bytes, int]:
    """Render the document revision and assemble it into one PDF.

    Returns ``(pdf_bytes, page_count)``. Raises ``ValueError`` when the code
    parses to zero pages (nothing to export); any pipeline exception
    propagates so the op handler can map it to a descriptive error.
    """
    pages = render_all_pages(code, custom_code, page_config, name, source_key, display_name)
    paper = str(page_config.get("page", "A4")).upper()
    return build_pdf_pages(pages, paper_sizes=(paper,) * len(pages))


def build_pdf_pages(
    pages: tuple[str, ...], *, paper_sizes: tuple[str, ...] | None = None,
) -> tuple[bytes, int]:
    """Assemble rendered pages into one vector PDF (also used by batch export)."""
    from reportlab.pdfgen import canvas as pdf_canvas  # type: ignore[import-untyped]
    from svglib.svglib import svg2rlg  # type: ignore[import-untyped]

    if not pages or len(pages) > 200:
        raise ValueError("PDF export requires between 1 and 200 pages")
    if paper_sizes is not None and len(paper_sizes) != len(pages):
        raise ValueError("PDF paper sizes must match the page count")
    pages = tuple(apply_pdf_font_fallbacks(page) for page in pages)
    register_pdf_fonts()

    out = io.BytesIO()
    canvas = pdf_canvas.Canvas(out)
    for index, svg in enumerate(pages):
        drawing = svg2rlg(io.BytesIO(sanitize_export_svg_xml(svg).encode("utf-8")))
        if drawing is None:  # pragma: no cover - defensive; svglib signals via exceptions
            raise ValueError("SVG conversion failed for a page")
        width, height = float(drawing.width), float(drawing.height)
        a5 = paper_sizes is not None and paper_sizes[index].upper() == "A5"
        page_size = (709 * 0.75, 1000 * 0.75) if a5 else (width, height)
        canvas.setPageSize(page_size)
        canvas.saveState()
        if a5:
            canvas.scale(page_size[0] / width, page_size[1] / height)
        drawing.drawOn(canvas, 0, 0)
        canvas.restoreState()
        canvas.showPage()
    canvas.save()
    return out.getvalue(), len(pages)
