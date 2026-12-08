#!/usr/bin/env python3
"""Generate Supplier Admission Committee Memo, Field Audit Guide & Peer Comparison (.docx) for supplier-evaluation-skill.

Features:
  - Single-page full-bleed dark-navy hardcover book cover (behind-text wp:anchor A4 artwork
    with >= 6.5 cm bottom safety margin so Page 1 never spills onto Page 2).
  - Page 2 Executive Summary (4-KPI Strip + 2x2 Core Verdict Cards + Chapter Directory).
  - All offline ECharts SVG charts extracted directly from deliver_supplier_board.py and
    batch-rasterized with the cover artwork into 2x Retina PNGs in ONE Playwright Chromium pass,
    embedded cleanly in bordered figure frames alongside their thematic sections.
  - Dedicated multi-supplier side-by-side comparison section (多候选供应商横向比选总表) when
    --peer-suppliers is supplied.
  - 7-class semantic highlighting, formal caliber & data hygiene disclosures, and glossary.
"""
from __future__ import annotations

import html as _html
import io
import pathlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

from deliver_supplier_board import render_supplier_board_html
from supplier_eval_model import build_supplier_scorecard_model
from supplier_forensics import build_supplier_forensics
from v2_visual_kit import (
    DOMAIN_GLOSSARY,
    _extract_caliber,
    _extract_exec_cards,
    _extract_hygiene_summary,
    sanitize_scope_copy,
)

_NAVY = "0B3768"
_COVER_GOLD = "D4AF6A"
_COVER_GOLD_LIGHT = "E2C17A"
_ACCENT = "0369A1"
_SLATE = "334155"
_MUTED = "64748B"
_INK = "0F172A"
_RISK = "B91C1C"
_WARN = "B45309"
_UP = "047857"

_LIGHT_BG = "E8F1FA"
_ZEBRA_BG = "F8FBFF"
_AMBER_BG = "FEF3C7"
_RED_BG = "FEE2E2"
_GREEN_BG = "ECFDF5"
_PANEL_BG = "F8FAFC"

_CN_NUMS = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]

_TONE_STYLE: Dict[str, Tuple[str, str]] = {
    "navy": (_NAVY, _LIGHT_BG),
    "accent": (_ACCENT, _LIGHT_BG),
    "warn": (_WARN, _AMBER_BG),
    "risk": (_RISK, _RED_BG),
    "ok": (_UP, _GREEN_BG),
}

_HL_TOKEN_RE = re.compile(
    r"(?P<tag>【[^】]{1,42}】)"
    r"|(?P<warn>中关注|需人工核验|审慎考察候选|常规复核候选|公开性边界|统计口径分层|待驻厂核验)"
    r"|(?P<risk>一票否决(?:（[^）]{1,30}）|/暂缓准入)?|触发红线预警|触发异常|失信被执行人?|限制高消费|破产重整|欠税公告|严重违法|高关注|高风险)"
    r"|(?P<up>高置信(?:（[^）]{1,18}）|\([^)]{1,18}\))?|优先入围候选|通过（无公开红线）|已确认|公开记录为\s*0|已核查处理|合规有效)"
    r"|(?P<act>驻厂核验|现场审厂|原件核验|核验原件|利益回避|补充核查|审厂验证)"
    r"|(?P<kw>「[^」]{1,42}」)"
    r"|(?P<num>(?:约\s*)?\d[\d,]*(?:\.\d+)?(?:\s*(?:亿元|万元|万|%|分|项|条|家|次|件|笔|个年度|天|个月|年))|第\s*\d+\s*名|\b20\d{2}-\d{2}-\d{2}\b)"
)

_HL_STYLE_MAP: Dict[str, Tuple[str, bool]] = {
    "tag": (_NAVY, True),
    "warn": (_WARN, True),
    "risk": (_RISK, True),
    "up": (_UP, True),
    "act": (_ACCENT, True),
    "kw": (_NAVY, True),
    "num": (_ACCENT, True),
}


def _fmt_nested(val: Any) -> str:
    if val in (None, "", [], {}):
        return "-"
    if isinstance(val, Mapping):
        if "value" in val and any(k in val for k in ("coinType", "unit")):
            raw_v = val.get("value")
            unit = str(val.get("unit") or "").strip()
            coin = str(val.get("coinType") or "").strip()
            try:
                num = float(raw_v)
                num_txt = f"{int(num):,}" if num.is_integer() else f"{num:,.2f}".rstrip("0").rstrip(".")
            except (TypeError, ValueError):
                num_txt = str(raw_v).strip()
            return f"{num_txt}{' ' + unit if unit else ''}{f'（{coin}）' if coin else ''}".strip() or "-"
        return "；".join(f"{k}: {_fmt_nested(v)}" for k, v in val.items() if v not in (None, "", [], {})) or "-"
    if isinstance(val, (list, tuple)):
        parts = [_fmt_nested(x) for x in val if x not in (None, "", [], {})]
        return "、".join(p for p in parts if p != "-") or "-"
    return str(val)


def _clean_text(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    raw = _fmt_nested(val)
    txt = sanitize_scope_copy(raw)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt or default


def _set_shading(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>')
    after_shd = {qn("w:noWrap"), qn("w:tcMar"), qn("w:textDirection"), qn("w:tcFitText"), qn("w:vAlign"), qn("w:hideMark")}
    for idx, child in enumerate(list(tc_pr)):
        if child.tag in after_shd:
            tc_pr.insert(idx, shd)
            return
    tc_pr.append(shd)


def _set_cell_borders(
    cell,
    *,
    top: Optional[Tuple[str, int]] = None,
    bottom: Optional[Tuple[str, int]] = None,
    left: Optional[Tuple[str, int]] = None,
    right: Optional[Tuple[str, int]] = None,
) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcBorders")):
        tc_pr.remove(old)
    parts: List[str] = []
    for side, spec in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        if spec is None:
            parts.append(f'<w:{side} w:val="none"/>')
        else:
            col, sz = spec
            parts.append(f'<w:{side} w:val="single" w:sz="{sz}" w:space="0" w:color="{col}"/>')
    bdr = parse_xml(f'<w:tcBorders {nsdecls("w")}>{"".join(parts)}</w:tcBorders>')
    after_bdr = {qn("w:shd"), qn("w:noWrap"), qn("w:tcMar"), qn("w:textDirection"), qn("w:tcFitText"), qn("w:vAlign"), qn("w:hideMark")}
    for idx, child in enumerate(list(tc_pr)):
        if child.tag in after_bdr:
            tc_pr.insert(idx, bdr)
            return
    tc_pr.append(bdr)


def _set_margins(cell, *, top: int = 70, bottom: int = 70, left: int = 95, right: int = 95) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(old)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    after_mar = {qn("w:textDirection"), qn("w:tcFitText"), qn("w:vAlign"), qn("w:hideMark")}
    for idx, child in enumerate(list(tc_pr)):
        if child.tag in after_mar:
            tc_pr.insert(idx, tc_mar)
            return
    tc_pr.append(tc_mar)


def _insert_tbl_borders(tbl_pr, xml_str: str) -> None:
    for old in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(old)
    borders = parse_xml(xml_str)
    for idx, child in enumerate(list(tbl_pr)):
        if child.tag in (qn("w:shd"), qn("w:tblLayout"), qn("w:tblCellMar"), qn("w:tblLook")):
            tbl_pr.insert(idx, borders)
            return
    tbl_pr.append(borders)


def _set_table_borders(table, inner_color: str = "CBD5E1") -> None:
    _insert_tbl_borders(
        table._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:left w:val="none"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:right w:val="none"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{inner_color}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{inner_color}"/>'
        '</w:tblBorders>',
    )


def _set_box_borders(table, border_color: str = "CBD5E1", sz: int = 6) -> None:
    _insert_tbl_borders(
        table._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:left w:val="single" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:bottom w:val="single" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:right w:val="single" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{border_color}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{border_color}"/>'
        '</w:tblBorders>',
    )


def _set_table_exact_width(table, total_dxa: int, col_widths_dxa: Sequence[int]) -> None:
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.insert(0, tbl_w)
    tbl_w.set(qn("w:w"), str(total_dxa))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_grid = table._tbl.tblGrid
    if tbl_grid is not None:
        for gc, w_dxa in zip(tbl_grid.findall(qn("w:gridCol")), col_widths_dxa):
            gc.set(qn("w:w"), str(w_dxa))


def _set_east_asia_font(run, font_name: str = "PingFang SC") -> None:
    run.font.name = font_name
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), font_name)
    r_fonts.set(qn("w:hAnsi"), font_name)
    r_fonts.set(qn("w:eastAsia"), font_name)


def _style_run(run, *, size: float = 9.0, bold: bool = False, color: str = _INK) -> None:
    _set_east_asia_font(run, "PingFang SC")
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def _add_highlighted_runs(
    paragraph,
    text: Any,
    *,
    base_size: float = 8.6,
    base_color: str = _INK,
    base_bold: bool = False,
) -> None:
    clean = _clean_text(text, default="-")
    if clean == "-":
        _style_run(paragraph.add_run("-"), size=base_size, bold=base_bold, color=_MUTED)
        return
    pos = 0
    for m in _HL_TOKEN_RE.finditer(clean):
        if m.start() > pos:
            _style_run(
                paragraph.add_run(clean[pos:m.start()]),
                size=base_size,
                bold=base_bold,
                color=base_color,
            )
        grp = m.lastgroup or "num"
        hl_color, hl_bold = _HL_STYLE_MAP.get(grp, (_ACCENT, True))
        _style_run(paragraph.add_run(m.group(0)), size=base_size, bold=hl_bold, color=hl_color)
        pos = m.end()
    if pos < len(clean):
        _style_run(
            paragraph.add_run(clean[pos:]),
            size=base_size,
            bold=base_bold,
            color=base_color,
        )


def _add_section_heading(doc: docx.Document, title: str, subtitle: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(11)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _style_run(p.add_run(_clean_text(title, title)), size=11.5, bold=True, color=_NAVY)
    p_pr = p._p.get_or_add_pPr()
    p_bdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="{_NAVY}"/></w:pBdr>'
    )
    after_bdr = {
        qn("w:shd"), qn("w:tabs"), qn("w:suppressAutoHyphens"), qn("w:kinsoku"),
        qn("w:wordWrap"), qn("w:overflowPunct"), qn("w:topLinePunct"), qn("w:autoSpaceDE"),
        qn("w:autoSpaceDN"), qn("w:bidi"), qn("w:adjustRightInd"), qn("w:snapToGrid"),
        qn("w:spacing"), qn("w:ind"), qn("w:contextualSpacing"), qn("w:mirrorIndents"),
        qn("w:suppressOverlap"), qn("w:jc"), qn("w:textDirection"), qn("w:textAlignment"),
        qn("w:textboxTightWrap"), qn("w:outlineLvl"), qn("w:divId"), qn("w:cnfStyle"), qn("w:rPr"),
    }
    for idx, child in enumerate(list(p_pr)):
        if child.tag in after_bdr:
            p_pr.insert(idx, p_bdr)
            break
    else:
        p_pr.append(p_bdr)
    if subtitle:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_before = Pt(0)
        sp.paragraph_format.space_after = Pt(4)
        sp.paragraph_format.keep_with_next = True
        _style_run(sp.add_run(_clean_text(subtitle, "")), size=8.5, color=_MUTED)


def _add_sub_heading(doc: docx.Document, title: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(7)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _style_run(p.add_run(_clean_text(title, title)), size=10.0, bold=True, color=_ACCENT)


def _add_callout(
    doc: docx.Document,
    title: str,
    body_lines: Sequence[str],
    *,
    bg_hex: str = _LIGHT_BG,
    border_hex: str = _NAVY,
) -> None:
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _insert_tbl_borders(
        tbl._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="none"/>'
        f'<w:left w:val="single" w:sz="24" w:space="0" w:color="{border_hex}"/>'
        '<w:bottom w:val="none"/>'
        '<w:right w:val="none"/>'
        '</w:tblBorders>',
    )
    row = tbl.rows[0]
    row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    cell = row.cells[0]
    cell.width = Cm(17.4)
    _set_shading(cell, bg_hex)
    _set_margins(cell, top=80, bottom=80, left=140, right=120)
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_before = Pt(0)
    p0.paragraph_format.space_after = Pt(3 if body_lines else 0)
    _style_run(p0.add_run(_clean_text(title, "")), size=9.5, bold=True, color=border_hex)
    for idx, line in enumerate(body_lines):
        if not str(line or "").strip():
            continue
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0 if idx == len(body_lines) - 1 else 3)
        _add_highlighted_runs(p, line, base_size=8.6, base_color=_SLATE)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def _add_styled_table(
    doc: docx.Document,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths_cm: Sequence[float],
    *,
    bold_first_col: bool = True,
    highlight_cols: set[int] | None = None,
    row_bg_overrides: Mapping[int, str] | None = None,
    empty_note: str = "",
    cell_pad_v: int = 56,
    font_size: float = 8.3,
) -> None:
    if not rows:
        if empty_note:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(5)
            _style_run(p.add_run(f"• {_clean_text(empty_note, '')}"), size=8.8, color=_MUTED)
        return

    hl_cols = highlight_cols or set()
    overrides = row_bg_overrides or {}
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_table_borders(tbl)

    hdr_row = tbl.rows[0]
    hdr_tr_pr = hdr_row._tr.get_or_add_trPr()
    hdr_tr_pr.append(OxmlElement("w:tblHeader"))
    hdr_tr_pr.append(OxmlElement("w:cantSplit"))
    for i, h in enumerate(headers):
        c = hdr_row.cells[i]
        c.width = Cm(widths_cm[i])
        _set_shading(c, _NAVY)
        _set_margins(c, top=70, bottom=70, left=80, right=80)
        c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p = c.paragraphs[0]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        _style_run(p.add_run(_clean_text(h, str(h))), size=8.5, bold=True, color="FFFFFF")

    for r_i, r_vals in enumerate(rows):
        row = tbl.rows[r_i + 1]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        bg = overrides.get(r_i) or (_ZEBRA_BG if r_i % 2 == 1 else "FFFFFF")
        for c_i, val in enumerate(r_vals):
            c = row.cells[c_i]
            c.width = Cm(widths_cm[c_i])
            _set_shading(c, bg)
            _set_margins(c, top=cell_pad_v, bottom=cell_pad_v, left=80, right=80)
            c.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            p = c.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            txt = _clean_text(val, default="-")
            if c_i in hl_cols:
                _add_highlighted_runs(
                    p,
                    txt,
                    base_size=font_size,
                    base_color=_INK,
                    base_bold=(bold_first_col and c_i == 0),
                )
            else:
                _style_run(
                    p.add_run(txt),
                    size=font_size,
                    bold=(bold_first_col and c_i == 0),
                    color=_INK if txt != "-" else _MUTED,
                )

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


# --------------------------------------------------------------------------- #
# Chart Extraction & Single-Batch 2x Retina PNG Rasterizer (Playwright)
# --------------------------------------------------------------------------- #

def _extract_labeled_svgs(board_html: str) -> List[Tuple[str, str, str, int]]:
    """Extract all pre-rendered static ECharts SVGs and their titles from board_html."""
    charts: List[Tuple[str, str, str, int]] = []
    if not board_html or "<svg" not in board_html:
        return charts
    for idx, m in enumerate(
        re.finditer(
            r'<div class="chart-card">[\s\S]*?<div class="panel-title">([\s\S]*?)</div>[\s\S]*?(<svg[\s\S]*?</svg>)',
            board_html,
        ),
        start=1,
    ):
        raw_title = re.sub(r"<[^>]+>", "", m.group(1))
        title = _clean_text(_html.unescape(raw_title), f"可视化图表 {idx}")
        svg = m.group(2)
        charts.append((f"chart_{idx}", title, svg, 920))
    return charts


def _build_cover_bg_svg() -> str:
    """Build full-bleed A4 (840x1188 = 210x297mm) dark-navy hardcover background SVG (zero text)."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 1188" width="840" height="1188">'
        '<defs>'
        '<linearGradient id="bgTop" x1="0" y1="0" x2="0.85" y2="1">'
        '<stop offset="0%" stop-color="#102F57"/>'
        '<stop offset="52%" stop-color="#0B2444"/>'
        '<stop offset="100%" stop-color="#081B35"/>'
        '</linearGradient>'
        '<linearGradient id="bgBot" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0%" stop-color="#071931"/>'
        '<stop offset="100%" stop-color="#051123"/>'
        '</linearGradient>'
        '<linearGradient id="spineShadow" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0%" stop-color="#030B17" stop-opacity="0.48"/>'
        '<stop offset="100%" stop-color="#030B17" stop-opacity="0"/>'
        '</linearGradient>'
        '</defs>'
        '<rect x="0" y="0" width="840" height="656" fill="url(#bgTop)"/>'
        '<circle cx="760" cy="180" r="330" fill="none" stroke="#60A5FA" stroke-opacity="0.08" stroke-width="1.5"/>'
        '<circle cx="760" cy="180" r="240" fill="none" stroke="#D4AF6A" stroke-opacity="0.10" stroke-width="1.2"/>'
        '<circle cx="760" cy="180" r="150" fill="none" stroke="#93C5FD" stroke-opacity="0.08" stroke-width="1"/>'
        '<line x1="500" y1="0" x2="840" y2="340" stroke="#93C5FD" stroke-opacity="0.06" stroke-width="1"/>'
        '<line x1="580" y1="0" x2="840" y2="260" stroke="#D4AF6A" stroke-opacity="0.08" stroke-width="1"/>'
        '<rect x="0" y="656" width="840" height="532" fill="url(#bgBot)"/>'
        '<rect x="0" y="655" width="840" height="2.2" fill="#D4AF6A"/>'
        '<rect x="0" y="0" width="26" height="1188" fill="url(#spineShadow)"/>'
        '<rect x="0" y="0" width="216" height="22" fill="#D4AF6A"/>'
        '<rect x="216" y="0" width="624" height="22" fill="#1A6FD1"/>'
        '<rect x="0" y="1170" width="216" height="18" fill="#D4AF6A"/>'
        '<rect x="216" y="1170" width="624" height="18" fill="#1A6FD1"/>'
        '</svg>'
    )


def _rasterize_svgs_to_png_bytes(items: Sequence[Tuple[str, str, int]]) -> Dict[str, bytes]:
    """Batch-render (key, svg_str, css_width_px) into 2x Retina PNG bytes in ONE Playwright pass."""
    if not items:
        return {}
    blocks: List[str] = []
    for idx, (key, svg, width_px) in enumerate(items):
        is_bleed = key == "_cover_bg"
        wrap_style = (
            f"display:inline-block;background:transparent;padding:0;width:{int(width_px)}px;box-sizing:border-box;"
            if is_bleed
            else f"display:inline-block;background:#ffffff;padding:8px 10px;width:{int(width_px)}px;box-sizing:border-box;"
        )
        blocks.append(
            f'<div class="svg-wrap" id="svg_{idx}" data-key="{_html.escape(key, quote=True)}" style="{wrap_style}">'
            f'{svg}</div>'
        )
    doc_html = (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "body{margin:0;padding:12px;background:#ffffff;"
        "font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Hiragino Sans GB','Microsoft YaHei',sans-serif;}"
        ".svg-wrap{margin-bottom:16px;}"
        ".svg-wrap svg{display:block;width:100%;height:auto;}"
        "</style></head><body>" + "".join(blocks) + "</body></html>"
    )
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        raise RuntimeError(f"Word 图表栅格化需要 Playwright + Chromium：{exc}") from exc

    png_map: Dict[str, bytes] = {}
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = p.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(viewport={"width": 1080, "height": 1400}, device_scale_factor=2)
            page = ctx.new_page()
            page.set_content(doc_html, wait_until="load")
            for idx, (key, _, _) in enumerate(items):
                png_bytes = page.locator(f"#svg_{idx}").screenshot(type="png")
                if not png_bytes:
                    raise RuntimeError(f"图表 {key} 栅格化返回空图片")
                png_map[key] = png_bytes
        finally:
            browser.close()
    return png_map


def _add_figure_block(
    doc: docx.Document,
    title: str,
    png_bytes: bytes,
    *,
    width_cm: float = 16.2,
    caption_note: str = "",
) -> None:
    """Embed a crisp 2x Retina chart PNG inside a bordered, page-break-safe figure frame."""
    tbl = doc.add_table(rows=2, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_box_borders(tbl, border_color="CBD5E1", sz=6)

    r0 = tbl.rows[0]
    r0._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    c0 = r0.cells[0]
    c0.width = Cm(17.4)
    _set_shading(c0, _PANEL_BG)
    _set_margins(c0, top=65, bottom=65, left=120, right=120)
    p0 = c0.paragraphs[0]
    p0.paragraph_format.space_before = Pt(0)
    p0.paragraph_format.space_after = Pt(0)
    p0.paragraph_format.keep_with_next = True
    _style_run(p0.add_run(_clean_text(title, "可视化图谱")), size=9.0, bold=True, color=_NAVY)

    r1 = tbl.rows[1]
    r1._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    c1 = r1.cells[0]
    c1.width = Cm(17.4)
    _set_shading(c1, "FFFFFF")
    _set_margins(c1, top=80, bottom=80, left=80, right=80)
    p1 = c1.paragraphs[0]
    p1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p1.paragraph_format.space_before = Pt(0)
    p1.paragraph_format.space_after = Pt(3 if caption_note else 0)
    p1.add_run().add_picture(io.BytesIO(png_bytes), width=Cm(width_cm))

    if caption_note:
        pn = c1.add_paragraph()
        pn.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pn.paragraph_format.space_before = Pt(0)
        pn.paragraph_format.space_after = Pt(0)
        _style_run(pn.add_run(_clean_text(caption_note, "")), size=7.8, color=_MUTED)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(5)


def _attach_full_bleed_page_bg(paragraph, bg_png_bytes: bytes) -> None:
    """Attach behind-text full-bleed A4 (21.0x29.7cm) floating background consuming zero flow height."""
    run = paragraph.add_run()
    run.add_picture(io.BytesIO(bg_png_bytes), width=Cm(21.0), height=Cm(29.7))
    drawing = run._r.find(qn("w:drawing"))
    if drawing is None:
        return
    inline = drawing.find(qn("wp:inline"))
    if inline is None:
        return

    extent = inline.find(qn("wp:extent"))
    doc_pr = inline.find(qn("wp:docPr"))
    c_nv = inline.find(qn("wp:cNvGraphicFramePr"))
    graphic = inline.find(qn("a:graphic"))

    anchor = parse_xml(
        f'<wp:anchor {nsdecls("wp")} '
        'distT="0" distB="0" distL="0" distR="0" '
        'simplePos="0" relativeHeight="0" '
        'behindDoc="1" locked="0" layoutInCell="0" allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/>'
        '<wp:positionH relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionH>'
        '<wp:positionV relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionV>'
        '</wp:anchor>'
    )
    if extent is not None:
        extent.set("cx", "7560000")
        extent.set("cy", "10692000")
        anchor.append(extent)
    anchor.append(parse_xml(f'<wp:effectExtent {nsdecls("wp")} l="0" t="0" r="0" b="0"/>'))
    anchor.append(parse_xml(f'<wp:wrapNone {nsdecls("wp")}/>'))
    if doc_pr is not None:
        doc_pr.set("name", "BookCoverBackground")
        anchor.append(doc_pr)
    if c_nv is not None:
        anchor.append(c_nv)
    if graphic is not None:
        anchor.append(graphic)

    drawing.remove(inline)
    drawing.append(anchor)


def _add_cover_page(
    doc: docx.Document,
    *,
    subject_name: str,
    verdict_level: str,
    confirm_reason: str,
    peer_count: int,
    dry_run: bool,
    gen_date: str,
    deep_on: bool,
    cover_bg_png: Optional[bytes] = None,
) -> None:
    """Render single-page full-bleed dark-navy book cover with >= 6.5 cm bottom safety margin."""
    p_en = doc.add_paragraph()
    p_en.paragraph_format.space_before = Pt(4)
    p_en.paragraph_format.space_after = Pt(4)
    if cover_bg_png:
        _attach_full_bleed_page_bg(p_en, cover_bg_png)
    _style_run(p_en.add_run("SUPPLIER ADMISSION & FULFILLMENT AUDIT  ·  COMMITTEE MEMO"), size=8.6, color="86A9D2")

    p_cat = doc.add_paragraph()
    p_cat.paragraph_format.space_before = Pt(0)
    p_cat.paragraph_format.space_after = Pt(0)
    _style_run(p_cat.add_run("供应商准入评估与履约压测 · 专项决策报告"), size=11.5, bold=True, color=_COVER_GOLD_LIGHT)

    p_rule = doc.add_paragraph()
    p_rule.paragraph_format.space_before = Pt(92)
    p_rule.paragraph_format.space_after = Pt(12)
    _style_run(p_rule.add_run("━━━━━━━━"), size=10.5, bold=True, color=_COVER_GOLD)

    p_main = doc.add_paragraph()
    p_main.paragraph_format.space_before = Pt(0)
    p_main.paragraph_format.space_after = Pt(10)
    p_main.paragraph_format.line_spacing = 1.18
    title_sz = 26.5 if len(subject_name) <= 15 else (22.5 if len(subject_name) <= 22 else 19.0)
    _style_run(p_main.add_run(subject_name), size=title_sz, bold=True, color="FFFFFF")

    sub_title = (
        f"供应商准入评审备忘录与 {peer_count} 家候选横向比选专报"
        if peer_count >= 2
        else "供应商准入评审备忘录、红线门禁与驻厂审核指引"
    )
    p_sub = doc.add_paragraph()
    p_sub.paragraph_format.space_before = Pt(0)
    p_sub.paragraph_format.space_after = Pt(14)
    _style_run(p_sub.add_run(sub_title), size=15.0, bold=True, color="D6E7FA")

    pillars = ["一票否决红线核查", "透明加权评估框架", "驻厂审厂验收清单"]
    if peer_count >= 2:
        pillars.insert(0, "多候选供应商横向比选")
    elif deep_on:
        pillars.append("资质履历与冲突排查")
    p_pil = doc.add_paragraph()
    p_pil.paragraph_format.space_before = Pt(0)
    p_pil.paragraph_format.space_after = Pt(8)
    _style_run(p_pil.add_run("   ｜   ".join(pillars[:4])), size=10.0, bold=True, color=_COVER_GOLD_LIGHT)

    p_role = doc.add_paragraph()
    p_role.paragraph_format.space_before = Pt(0)
    p_role.paragraph_format.space_after = Pt(0)
    _style_run(p_role.add_run(f"评审定性：{_clean_text(verdict_level, '-')}"), size=9.8, color="94B6DA")

    gap_pt = 128 if len(subject_name) <= 15 else (98 if len(subject_name) <= 26 else 74)
    p_gap = doc.add_paragraph()
    p_gap.paragraph_format.space_before = Pt(gap_pt)
    p_gap.paragraph_format.space_after = Pt(0)
    p_gap.paragraph_format.line_spacing = Pt(1)
    p_gap.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY

    status_lbl = "离线样例演练数据" if dry_run else "多域公开工商、司法、资质及工厂渠道实采"
    colophon_rows = [
        ("主评估对象", subject_name),
        ("主体确认", _clean_text(confirm_reason, "-")),
        ("数据形态", status_lbl),
        ("报告日期", gen_date),
    ]
    ftbl = doc.add_table(rows=len(colophon_rows), cols=2)
    ftbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    ftbl.autofit = False
    _set_table_exact_width(ftbl, 9185, (1701, 7484))
    _insert_tbl_borders(
        ftbl._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="1C385E"/>'
        '<w:left w:val="none"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="1C385E"/>'
        '<w:right w:val="none"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="1C385E"/>'
        '<w:insideV w:val="none"/>'
        '</w:tblBorders>',
    )
    for idx, (lk, lv) in enumerate(colophon_rows):
        row = ftbl.rows[idx]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        c0, c1 = row.cells[0], row.cells[1]
        c0.width = Cm(3.0)
        c1.width = Cm(13.2)
        _set_margins(c0, top=62, bottom=62, left=0, right=60)
        _set_margins(c1, top=62, bottom=62, left=40, right=0)
        c0.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        c1.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_before = Pt(0)
        p0.paragraph_format.space_after = Pt(0)
        _style_run(p0.add_run(lk), size=9.2, bold=True, color="8FB2D9")
        p1 = c1.paragraphs[0]
        p1.paragraph_format.space_before = Pt(0)
        p1.paragraph_format.space_after = Pt(0)
        _style_run(
            p1.add_run(_clean_text(lv, "-")),
            size=9.5 if idx == 0 else 9.0,
            bold=(idx == 0),
            color="FFFFFF" if idx == 0 else "DCE8F6",
        )

    p_foot = doc.add_paragraph()
    p_foot.paragraph_format.space_before = Pt(10)
    p_foot.paragraph_format.space_after = Pt(0)
    _style_run(
        p_foot.add_run("本评审备忘录基于公开商业与政务信息整理研判，终评准入权归属采购委员会并须结合现场审厂与财报复核。"),
        size=8.0,
        color="6D8FB8",
    )


def _add_executive_summary_page(
    doc: docx.Document,
    *,
    subject_name: str,
    kpi_tiles: Sequence[Tuple[str, str, str]],
    exec_cards: Sequence[Mapping[str, str]],
    toc_titles: Sequence[str],
    verdict_level: str,
) -> None:
    """Render Page 2 Executive Summary: 4-KPI Strip + 2x2 Verdict Cards + Chapter Directory."""
    _add_section_heading(
        doc,
        "执行摘要与报告导览",
        "提炼红线门禁结果、核心履约研判与多候选比选概览，便于采购委员会快速推进初筛与驻厂排期。",
    )

    ktbl = doc.add_table(rows=1, cols=4)
    ktbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    ktbl.autofit = False
    _set_box_borders(ktbl, border_color="CBD5E1", sz=6)
    krow = ktbl.rows[0]
    krow._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    for idx, (lbl, val, hint) in enumerate(kpi_tiles[:4]):
        c = krow.cells[idx]
        c.width = Cm(4.35)
        _set_shading(c, _PANEL_BG)
        _set_margins(c, top=80, bottom=80, left=88, right=82)
        pl = c.paragraphs[0]
        pl.paragraph_format.space_before = Pt(0)
        pl.paragraph_format.space_after = Pt(2)
        _style_run(pl.add_run(_clean_text(lbl, "-")), size=8.0, bold=True, color=_MUTED)
        pv = c.add_paragraph()
        pv.paragraph_format.space_before = Pt(0)
        pv.paragraph_format.space_after = Pt(2)
        _style_run(pv.add_run(_clean_text(val, "-")), size=11.0, bold=True, color=_NAVY)
        ph = c.add_paragraph()
        ph.paragraph_format.space_before = Pt(0)
        ph.paragraph_format.space_after = Pt(0)
        _style_run(ph.add_run(_clean_text(hint, "")), size=7.4, color=_MUTED)

    sp2 = doc.add_paragraph()
    sp2.paragraph_format.space_before = Pt(0)
    sp2.paragraph_format.space_after = Pt(6)

    p_hdr = doc.add_paragraph()
    p_hdr.paragraph_format.space_before = Pt(2)
    p_hdr.paragraph_format.space_after = Pt(5)
    p_hdr.paragraph_format.keep_with_next = True
    _style_run(p_hdr.add_run("核心评审研判摘要"), size=10.8, bold=True, color=_NAVY)

    cards_list = list(exec_cards or [])[:4]
    if cards_list:
        n_rows = (len(cards_list) + 1) // 2
        ctbl = doc.add_table(rows=n_rows, cols=2)
        ctbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        ctbl.autofit = False
        _set_box_borders(ctbl, border_color="CBD5E1", sz=6)
        for idx, card in enumerate(cards_list):
            r_i, c_i = divmod(idx, 2)
            row = ctbl.rows[r_i]
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            cell = row.cells[c_i]
            cell.width = Cm(8.7)
            tone = str(card.get("tone") or "navy")
            accent_hex, _ = _TONE_STYLE.get(tone, (_NAVY, _LIGHT_BG))
            _set_cell_borders(
                cell,
                top=(accent_hex, 12),
                left=("CBD5E1", 4),
                right=("CBD5E1", 4),
                bottom=("CBD5E1", 4),
            )
            _set_shading(cell, "FFFFFF")
            _set_margins(cell, top=80, bottom=80, left=100, right=96)
            ptag = cell.paragraphs[0]
            ptag.paragraph_format.space_before = Pt(0)
            ptag.paragraph_format.space_after = Pt(3)
            _style_run(ptag.add_run(f"【{_clean_text(card.get('tag'), '核心研判')}】 "), size=8.4, bold=True, color=accent_hex)
            _style_run(ptag.add_run(_clean_text(card.get("title"), "-")), size=9.0, bold=True, color=_INK)
            body_txt = _clean_text(card.get("body"), "-")
            if len(body_txt) > 210:
                body_txt = body_txt[:209].rstrip("，、；") + "…"
            pbody = cell.add_paragraph()
            pbody.paragraph_format.space_before = Pt(0)
            pbody.paragraph_format.space_after = Pt(0)
            _add_highlighted_runs(pbody, body_txt, base_size=8.3, base_color=_SLATE)
        if len(cards_list) % 2 == 1:
            empty_c = ctbl.rows[n_rows - 1].cells[1]
            empty_c.width = Cm(8.7)
            _set_shading(empty_c, _PANEL_BG)
            empty_c.paragraphs[0].paragraph_format.space_after = Pt(0)

    sp3 = doc.add_paragraph()
    sp3.paragraph_format.space_before = Pt(0)
    sp3.paragraph_format.space_after = Pt(8)

    p_toc = doc.add_paragraph()
    p_toc.paragraph_format.space_before = Pt(2)
    p_toc.paragraph_format.space_after = Pt(5)
    p_toc.paragraph_format.keep_with_next = True
    _style_run(p_toc.add_run("报告章节目录"), size=10.8, bold=True, color=_NAVY)

    labeled_toc = [f"{_CN_NUMS[i]}、{t}" for i, t in enumerate(toc_titles[:10])]
    half = (len(labeled_toc) + 1) // 2
    toc_tbl = doc.add_table(rows=half, cols=2)
    toc_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    toc_tbl.autofit = False
    _set_table_borders(toc_tbl, inner_color="E2E8F0")
    for r_i in range(half):
        row = toc_tbl.rows[r_i]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        bg = _PANEL_BG if r_i % 2 == 0 else "FFFFFF"
        for col_i, item_idx in enumerate((r_i, r_i + half)):
            c = row.cells[col_i]
            c.width = Cm(8.7)
            _set_shading(c, bg)
            _set_margins(c, top=62, bottom=62, left=100, right=92)
            p = c.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            if item_idx < len(labeled_toc):
                _style_run(p.add_run(labeled_toc[item_idx]), size=8.8, bold=True, color=_NAVY)
            else:
                _style_run(p.add_run(""), size=8.8, color=_MUTED)

    sp4 = doc.add_paragraph()
    sp4.paragraph_format.space_before = Pt(6)
    sp4.paragraph_format.space_after = Pt(0)
    _style_run(sp4.add_run("阅读提示："), size=8.3, bold=True, color=_NAVY)
    _style_run(
        sp4.add_run(
            f"本评审备忘录针对「{subject_name}」（定性：{_clean_text(verdict_level, '-')}）编撰，完整保留高清图表、透明加权评估框架及驻厂审核清单，可直接用于采购委员会会审签批。"
        ),
        size=8.3,
        color=_MUTED,
    )
    doc.add_page_break()


def build_supplier_docx(
    payload: Mapping[str, Any],
    output_path: str | pathlib.Path,
    *,
    cockpit_html: Optional[str] = None,
) -> pathlib.Path:
    """Build Supplier Admission Review Memo (.docx) with Cover, 2x Retina Charts & Peer Comparison."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    dry_run = bool(ds.get("dry_run"))
    model = core.get("supplier_scorecard") or build_supplier_scorecard_model(payload, dry_run=dry_run)
    forensics = core.get("supplier_forensics") or build_supplier_forensics(model, report=payload, dry_run=dry_run)
    ds_enabled = ds.get("enabled_modules") or {}
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", True)
    )
    peer_comp = list(model.get("peer_comparison") or core.get("peer_comparison") or [])

    subject_name = _clean_text(model.get("subject_name") or (payload.get("subject") or {}).get("enterprise"), "目标供应商")
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    verdict_level = _clean_text(model.get("verdict_level"), "-")
    confirm_reason = _clean_text(model.get("confirm_reason"), "-")
    fk = forensics.get("summary_kpis") or {}
    qual = forensics.get("qual_summary") or {}
    bid = forensics.get("bidding_summary") or {}
    qr = ds.get("quality_report") or {}

    # Extract all pre-rendered SVGs from board HTML & batch-rasterize with cover bg in ONE Playwright call
    html_src = cockpit_html if cockpit_html is not None else render_supplier_board_html(payload)
    extracted_charts = _extract_labeled_svgs(html_src)
    raster_jobs: List[Tuple[str, str, int]] = [("_cover_bg", _build_cover_bg_svg(), 840)]
    for key, _, svg, width_px in extracted_charts:
        raster_jobs.append((key, svg, width_px))
    png_by_key = _rasterize_svgs_to_png_bytes(raster_jobs)

    placed_chart_keys: set[str] = set()

    def _find_chart(keywords: Sequence[str]) -> Optional[Tuple[str, str]]:
        for key, title, _, _ in extracted_charts:
            if key in placed_chart_keys:
                continue
            if any(kw in title for kw in keywords):
                placed_chart_keys.add(key)
                return key, title
        return None

    caliber_obj = _extract_caliber(payload)
    hyg_obj = _extract_hygiene_summary(payload)
    exec_cards = _extract_exec_cards(payload)

    veto_hits = [v for v in (model.get("veto_checks") or []) if bool(v.get("triggered"))]
    veto_hit = bool(veto_hits)
    kpi_tiles = [
        ("红线门禁状态", f"触发 {len(veto_hits)} 项" if veto_hit else "未触发自动红线", "一票否决核查门禁"),
        ("高新认证 / 标讯", f"{qual.get('hitech_count', 0)} 项 / {bid.get('bid_count', 0)} 条" if deep_on else f"{len(model.get('criteria') or [])} 个维度", "公开资质与招投标履历"),
        ("履约压测 / 冲突", f"{fk.get('stress_alerts', 0)} 项 / {fk.get('conflict_links', 0)} 项", f"已核查关联主体 {fk.get('probed_entities', 0)} 家"),
        (
            "横向比选候选" if len(peer_comp) >= 2 else "多维证据覆盖",
            f"{len(peer_comp)} 家对比" if len(peer_comp) >= 2 else f"{qr.get('coverage_pct', '-')}%",
            f"首推 {peer_comp[0].get('name', '-')[:8]}" if len(peer_comp) >= 2 else f"有效章节 {qr.get('populated_sections', '-')}/{qr.get('total_sections', '-')}",
        ),
    ]

    toc_titles = ["口径与边界及数据问题处理"]
    if len(peer_comp) >= 2:
        toc_titles.append("多候选供应商横向比选总表")
    toc_titles.extend([
        "合规红线与一票否决核查",
        "供应商档案与产线渠道公开线索",
        "建议加权评估维度与审厂引导",
        "现场审厂与资料验收清单",
        "履约压力测试、资质履历与关联排查" if deep_on else "履约压力测试与资源核验",
        "指标口径与专业术语注释",
    ])

    doc = docx.Document()
    sec_cover = doc.sections[0]
    sec_cover.page_width = Cm(21.0)
    sec_cover.page_height = Cm(29.7)
    sec_cover.top_margin = Cm(1.8)
    sec_cover.bottom_margin = Cm(1.8)
    sec_cover.left_margin = Cm(2.4)
    sec_cover.right_margin = Cm(2.4)
    sec_cover.header_distance = Cm(0.8)
    sec_cover.footer_distance = Cm(0.8)

    _add_cover_page(
        doc,
        subject_name=subject_name,
        verdict_level=verdict_level,
        confirm_reason=confirm_reason,
        peer_count=len(peer_comp),
        dry_run=dry_run,
        gen_date=gen_date,
        deep_on=deep_on,
        cover_bg_png=png_by_key.get("_cover_bg"),
    )

    sec_body = doc.add_section(WD_SECTION.NEW_PAGE)
    sec_break_p = doc.paragraphs[-1]
    sec_break_p.paragraph_format.space_before = Pt(0)
    sec_break_p.paragraph_format.space_after = Pt(0)
    sec_break_p.paragraph_format.line_spacing = Pt(1)
    sec_break_p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY

    sec_body.page_width = Cm(21.0)
    sec_body.page_height = Cm(29.7)
    sec_body.top_margin = Cm(1.8)
    sec_body.bottom_margin = Cm(1.8)
    sec_body.left_margin = Cm(1.8)
    sec_body.right_margin = Cm(1.8)
    sec_body.header_distance = Cm(0.9)
    sec_body.footer_distance = Cm(0.9)
    sec_body.different_first_page_header_footer = False
    sec_body.header.is_linked_to_previous = False
    sec_body.footer.is_linked_to_previous = False

    hdr_p = sec_body.header.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _style_run(hdr_p.add_run(f"供应商准入评审备忘录 · {subject_name}"), size=8.0, color=_MUTED)

    ftr_p = sec_body.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _style_run(ftr_p.add_run(f"供应商准入评估与履约压测专报 ｜ {subject_name} ｜ 生成日期：{gen_date}"), size=7.8, color=_MUTED)

    _add_executive_summary_page(
        doc,
        subject_name=subject_name,
        kpi_tiles=kpi_tiles,
        exec_cards=exec_cards,
        toc_titles=toc_titles,
        verdict_level=verdict_level,
    )

    sec_idx = 0
    fig_idx = 0

    def _sec(title: str, subtitle: str = "") -> None:
        nonlocal sec_idx
        num = _CN_NUMS[sec_idx] if sec_idx < len(_CN_NUMS) else str(sec_idx + 1)
        sec_idx += 1
        _add_section_heading(doc, f"{num}、{title}", subtitle)

    def _embed_chart(match: Optional[Tuple[str, str]], caption_note: str = "") -> None:
        nonlocal fig_idx
        if not match:
            return
        k, t = match
        if k not in png_by_key:
            return
        fig_idx += 1
        _add_figure_block(doc, f"图 {fig_idx}：{t}", png_by_key[k], width_cm=16.2, caption_note=caption_note)

    # Section 1: 口径与边界及数据问题处理
    _sec("口径与边界及数据问题处理", "明确供应商公开数据采集范围、参考依据、红线门禁边界与清洗处理记录。")
    box_bg = _RED_BG if veto_hit else (_AMBER_BG if not model.get("subject_confirmed") else _LIGHT_BG)
    box_bdr = "DC2626" if veto_hit else ("D97706" if not model.get("subject_confirmed") else _NAVY)
    _add_callout(
        doc,
        f"评审定性：{verdict_level}  ｜  建议动作：{_clean_text(model.get('verdict_recommendation'), '-')}",
        [
            _clean_text(model.get("verdict_summary"), ""),
            _clean_text(model.get("methodology_note"), ""),
        ],
        bg_hex=box_bg,
        border_hex=box_bdr,
    )
    _add_styled_table(
        doc,
        ["口径与边界维度", "说明"],
        [
            ["数据范围", caliber_obj.get("data_scope", "-")],
            ["参考依据", caliber_obj.get("reference_basis", "-")],
            ["需要注意的点", caliber_obj.get("attention_text", "-")],
        ],
        [3.4, 14.0],
        highlight_cols={1},
    )
    _add_sub_heading(doc, "数据问题发现以及处理方式")
    hyg_rows = [
        [it.get("问题类型", "数据核查"), it.get("发现情况", "-"), it.get("处理方式", "-")]
        for it in (hyg_obj.get("findings") or [])
    ]
    _add_styled_table(doc, ["核查项", "发现情况", "处理方式"], hyg_rows, [3.2, 7.1, 7.1], highlight_cols={1, 2})

    # Optional Dedicated Section: 多候选供应商横向比选总表
    if len(peer_comp) >= 2:
        _sec(
            "多候选供应商横向比选总表",
            "在同一 6 维加权基准规则（司法合规30%·资本资信15%·高新资质20%·工厂产线15%·渠道标讯10%·稳健活力10%）与一票否决门禁下横向对比全部候选供应商。",
        )
        _embed_chart(_find_chart(["横向对比", "多候选"]), "说明：展示全部候选供应商按同一公开基准规则折算的综合参考得分对比，触发一票否决主体自动降级排后。")
        peer_rows = [
            [
                f"{p.get('rank', '-')}\n({p.get('role', '-')})",
                p.get("name", "-"),
                p.get("weighted_score_display", "-"),
                p.get("veto_status", "-"),
                p.get("registered_capital", "-"),
                p.get("hitech_cert_display", "-"),
                p.get("litigation_display", "-"),
                p.get("factory_channel_display", "-"),
            ]
            for p in peer_comp
        ]
        row_bgs: Dict[int, str] = {}
        for idx_p, p in enumerate(peer_comp):
            if p.get("veto_triggered"):
                row_bgs[idx_p] = _RED_BG
            elif idx_p == 0:
                row_bgs[idx_p] = _GREEN_BG
        _add_styled_table(
            doc,
            ["排名/角色", "供应商名称", "加权基准分", "红线一票否决", "注册资本", "高新/资质数", "司法涉诉计数", "工厂/渠道信号"],
            peer_rows,
            [1.6, 2.5, 1.8, 2.3, 1.8, 2.1, 2.5, 2.8],
            highlight_cols={2, 3},
            row_bg_overrides=row_bgs,
            font_size=7.8,
        )

    # Section: 合规红线与一票否决核查
    _sec("合规红线与一票否决核查", "汇总司法暴露、限制高消费、严重违法、欠税及破产重整公开核查结果。")
    _embed_chart(_find_chart(["红线合规", "风险维度"]), "说明：展示红线合规与风险维度公开检索观察计数。")
    _add_styled_table(
        doc,
        ["门禁维度", "核查状态", "公开记录摘要"],
        [[v.get("item"), v.get("status"), v.get("value")] for v in (model.get("veto_checks") or [])],
        [4.2, 3.6, 9.6],
        highlight_cols={1, 2},
    )

    # Section: 供应商档案与产线/渠道公开线索
    _sec("供应商档案与产线渠道公开线索", "平台产线、设备及账期标签仅为公开线索，不可替代驻厂验证与财报审计。")
    _embed_chart(_find_chart(["覆盖度"]), "说明：反映本次公开采集在供应商核心评估维度中的信息覆盖程度，缺项须在线下审厂阶段补齐。")
    prof_rows = [[k, v] for k, v in (model.get("profile") or {}).items()]
    _add_styled_table(doc, ["主体/平台字段", "内容"], prof_rows, [4.6, 12.8], highlight_cols={1})
    fc_rows = [[k, v] for k, v in (model.get("factory_clues") or {}).items()]
    if fc_rows:
        _add_sub_heading(doc, "工厂平台公开线索")
        _add_styled_table(doc, ["工厂平台字段", "公开线索"], fc_rows, [4.6, 12.8], highlight_cols={1})

    # Section: 建议加权评估维度
    _sec("建议加权评估维度与审厂引导", "人工打分请在配套 Excel 打分卡 Sheet2 E 列填写，Word 供采购委员会审议框架使用。")
    _embed_chart(_find_chart(["权重结构", "权重"]), "说明：展示采购准入评估默认权重配置结构，采购委员会可按品类属性在配套 Excel 中动态调整。")
    for key, title, _, _ in extracted_charts:
        if key not in placed_chart_keys:
            placed_chart_keys.add(key)
            _embed_chart((key, title))

    c_rows = [
        [c.get("id"), c.get("dimension"), f"{round(float(c.get('weight', 0)) * 100)}%", c.get("fact"), c.get("audit_guide")]
        for c in (model.get("criteria") or [])
    ]
    _add_styled_table(doc, ["编号", "评估维度", "参考权重", "公开线索汇总", "审厂验证要点"], c_rows, [1.5, 2.8, 1.8, 5.5, 5.8], highlight_cols={2, 3})

    # Section: 现场审厂与资料验收清单
    _sec("现场审厂与资料验收清单（QA / 采购委员会）", "面向驻厂质量审核与采购合规核验的必查动作清单。")
    fa_rows = [
        [a.get("id"), a.get("area"), a.get("check"), a.get("evidence")]
        for a in (model.get("audit_checklist") or [])
    ]
    _add_styled_table(doc, ["编号", "审核领域", "现场必查动作", "对应公开线索"], fa_rows, [1.5, 2.6, 8.3, 5.0], highlight_cols={2})

    # Section: 履约压力测试、资质履历与隐性关联排查
    _sec(
        "履约压力测试、资质履历与隐性关联排查" if deep_on else "履约压力测试与资源核验",
        _clean_text(forensics.get("methodology"), "仅列示客观对比线索，评审打分权仍归属采购委员会。"),
    )
    st_rows = [
        [s.get("dimension"), s.get("severity"), f"{s.get('signal_a')} vs {s.get('signal_b')}", s.get("audit_action")]
        for s in (forensics.get("stress_checks") or [])
    ]
    _add_styled_table(
        doc,
        ["履约压力维度", "关注级", "客观压力对照", "现场核验动作"],
        st_rows,
        [3.2, 2.0, 6.2, 6.0],
        highlight_cols={1, 3},
        empty_note="当前样本未触发履约承压冲突预警。",
    )
    if deep_on:
        cf_rows = [
            [c.get("target_entity"), c.get("relation_role"), c.get("conflict_type"), c.get("severity"), c.get("evidence_chain")]
            for c in (forensics.get("conflict_and_collusion") or [])
        ]
        if cf_rows:
            _add_sub_heading(doc, f"采购方利益冲突与同行隐性关联排查（检出 {len(cf_rows)} 项）")
            _add_styled_table(
                doc,
                ["比对主体", "主体角色", "排查类型", "关注级", "股权/实控人/高管/同址同电证据链"],
                cf_rows,
                [4.2, 2.8, 3.0, 1.8, 5.6],
                highlight_cols={3, 4},
            )
        _add_sub_heading(doc, "资质证书、历史中标履历与下游客户背书")
        _add_styled_table(
            doc,
            ["资质与标讯专项维度", "核验摘要"],
            [
                ["高新证书 / 资质总量", f"高新 {qual.get('hitech_count', 0)} 条（{qual.get('hitech_latest', '-')}）｜资质总览 {qual.get('cert_total', '-')}"],
                ["公开中标/投标履历", f"标讯 {bid.get('bid_count', 0)} 条｜高频合作甲方：{bid.get('top_buyers', '-')}"],
                ["渠道披露核心客户", str(qual.get("top_customers") or "-")],
            ],
            [4.8, 12.6],
            highlight_cols={1},
        )
        sub_rows = [
            [s.get("name"), s.get("ratio"), s.get("status"), s.get("severity"), s.get("risk_flags")]
            for s in (forensics.get("subsidiary_contagion") or [])[:8]
        ]
        if sub_rows:
            _add_sub_heading(doc, f"核心关联子公司履约风险传导（抽检 {len(sub_rows)} 家）")
            _add_styled_table(
                doc,
                ["核心被投子公司", "持股比例", "经营状态", "关注级", "司法/执行暴露"],
                sub_rows,
                [5.2, 2.0, 2.8, 2.0, 5.4],
                highlight_cols={3, 4},
            )

    # Last Section: 指标口径与专业术语注释
    _sec("指标口径与专业术语注释", "对本备忘录涉及的评估框架、一票否决红线与横向比选规则做统一解释。")
    _add_styled_table(
        doc,
        ["专业术语", "口径定义与业务解读"],
        [[term, defn] for term, defn in DOMAIN_GLOSSARY],
        [4.2, 13.2],
        highlight_cols={1},
        cell_pad_v=40,
    )

    out = pathlib.Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out
