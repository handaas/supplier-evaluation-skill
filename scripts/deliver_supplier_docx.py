#!/usr/bin/env python3
"""Generate Supplier Admission Committee Memo & Field Audit Guide (.docx) for supplier-evaluation-skill."""
from __future__ import annotations

import pathlib
from typing import Any, Mapping, Sequence

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

from supplier_eval_model import build_supplier_scorecard_model
from supplier_forensics import build_supplier_forensics


_NAVY = "0B3768"
_SLATE = "334155"
_MUTED = "64748B"
_RED_BG = "FEE2E2"
_AMBER_BG = "FEF3C7"
_LIGHT_BG = "E8F1FA"
_ZEBRA_BG = "F8FBFF"


def _shade(cell, color_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    tc_pr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{color_hex}"/>'))


def _margins(cell, *, top: int = 75, bottom: int = 75, left: int = 110, right: int = 110) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(old)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        n = OxmlElement(f"w:{side}")
        n.set(qn("w:w"), str(val))
        n.set(qn("w:type"), "dxa")
        tc_mar.append(n)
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


def _borders(table) -> None:
    _insert_tbl_borders(
        table._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:left w:val="none"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:right w:val="none"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '</w:tblBorders>',
    )


def _run(run, *, size: float = 9.5, bold: bool = False, color: str = "0F172A") -> None:
    run.font.name = "PingFang SC"
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def _heading(doc: docx.Document, title: str, note: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(11)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _run(p.add_run(title), size=11.5, bold=True, color=_NAVY)
    pPr = p._p.get_or_add_pPr()
    pBdr = parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="{_NAVY}"/></w:pBdr>')
    after_bdr = {qn("w:shd"), qn("w:tabs"), qn("w:spacing"), qn("w:ind"), qn("w:jc"), qn("w:rPr")}
    inserted = False
    for idx, child in enumerate(list(pPr)):
        if child.tag in after_bdr:
            pPr.insert(idx, pBdr)
            inserted = True
            break
    if not inserted:
        pPr.append(pBdr)
    if note:
        np = doc.add_paragraph()
        np.paragraph_format.space_before = Pt(0)
        np.paragraph_format.space_after = Pt(4)
        _run(np.add_run(note), size=8.5, color=_MUTED)


def _table(doc: docx.Document, headers: Sequence[str], rows: Sequence[Sequence[Any]], widths_cm: Sequence[float]) -> None:
    if not rows:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(5)
        _run(p.add_run("• 当前维度未返回公开记录（请在现场审厂阶段重点补查）。"), size=9.0, color=_MUTED)
        return
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _borders(tbl)
    tbl.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    tbl.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    for i, h in enumerate(headers):
        c = tbl.rows[0].cells[i]
        c.width = Cm(widths_cm[i])
        _shade(c, _NAVY)
        _margins(c)
        c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p = c.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        _run(p.add_run(h), size=9.0, bold=True, color="FFFFFF")
    for r_i, vals in enumerate(rows):
        row = tbl.rows[r_i + 1]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        bg = _ZEBRA_BG if r_i % 2 == 1 else "FFFFFF"
        for c_i, val in enumerate(vals):
            c = row.cells[c_i]
            c.width = Cm(widths_cm[c_i])
            _shade(c, bg)
            _margins(c, top=60, bottom=60)
            p = c.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            _run(p.add_run("-" if val in (None, "") else str(val)), size=8.5, bold=(c_i == 0))
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)


def build_supplier_docx(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    """Build Supplier Admission Review Memo (.docx) with redline gate and audit checklist."""
    core = payload.get("core_analysis") or {}
    model = core.get("supplier_scorecard") or build_supplier_scorecard_model(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )

    doc = docx.Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(1.8)
    sec.bottom_margin = Cm(1.8)
    sec.left_margin = Cm(1.8)
    sec.right_margin = Cm(1.8)

    banner = doc.add_table(rows=1, cols=1)
    banner.alignment = WD_TABLE_ALIGNMENT.CENTER
    banner.autofit = False
    bc = banner.rows[0].cells[0]
    bc.width = Cm(17.4)
    _shade(bc, _NAVY)
    _margins(bc, top=140, bottom=140, left=180, right=180)
    p1 = bc.paragraphs[0]
    p1.paragraph_format.space_after = Pt(3)
    _run(p1.add_run(f"供应商准入评审备忘录（Admission Review Memo）· {model.get('subject_name', '-')}"), size=13.0, bold=True, color="FFFFFF")
    p2 = bc.add_paragraph()
    p2.paragraph_format.space_after = Pt(0)
    _run(p2.add_run(str(model.get("banner_note") or "")), size=8.5, color="DCEBFF")

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)

    veto_hit = any(bool(v.get("triggered")) for v in (model.get("veto_checks") or []))
    box_bg = _RED_BG if veto_hit else (_AMBER_BG if not model.get("subject_confirmed") else _LIGHT_BG)
    box_bdr = "DC2626" if veto_hit else ("D97706" if not model.get("subject_confirmed") else _NAVY)
    callout = doc.add_table(rows=1, cols=1)
    callout.alignment = WD_TABLE_ALIGNMENT.CENTER
    callout.autofit = False
    cc = callout.rows[0].cells[0]
    cc.width = Cm(17.4)
    _shade(cc, box_bg)
    _margins(cc, top=100, bottom=100, left=160, right=140)
    _insert_tbl_borders(
        callout._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="none"/>'
        f'<w:left w:val="single" w:sz="24" w:space="0" w:color="{box_bdr}"/>'
        '<w:bottom w:val="none"/><w:right w:val="none"/>'
        '</w:tblBorders>',
    )
    cp1 = cc.paragraphs[0]
    cp1.paragraph_format.space_after = Pt(2)
    _run(cp1.add_run(f"评审定性：{model.get('verdict_level', '-')}  ｜  建议动作：{model.get('verdict_recommendation', '-')}"), size=10.0, bold=True)
    cp2 = cc.add_paragraph()
    cp2.paragraph_format.space_after = Pt(2)
    _run(cp2.add_run(str(model.get("verdict_summary") or "")), size=9.0, color=_SLATE)
    cp3 = cc.add_paragraph()
    cp3.paragraph_format.space_after = Pt(0)
    _run(cp3.add_run(str(model.get("methodology_note") or "")), size=8.5, color=_MUTED)

    _heading(doc, "一、合规红线与一票否决核查", "汇总司法暴露、限高、严重违法、欠税及破产探测结果。")
    _table(
        doc,
        ["门禁维度", "核查状态", "公开记录摘要"],
        [[v.get("item"), v.get("status"), v.get("value")] for v in (model.get("veto_checks") or [])],
        [4.2, 3.6, 9.6],
    )

    _heading(doc, "二、供应商档案与产线/渠道公开线索", "平台产线、设备及账期标签仅为公开线索，不可替代驻厂验证。")
    prof_rows = [[k, v] for k, v in (model.get("profile") or {}).items()]
    _table(doc, ["主体/平台字段", "内容"], prof_rows, [4.6, 12.8])

    fc_rows = [[k, v] for k, v in (model.get("factory_clues") or {}).items()]
    if fc_rows:
        _table(doc, ["工厂平台字段", "公开线索"], fc_rows, [4.6, 12.8])

    _heading(doc, "三、建议加权评估维度（权重框架 & 现场评审引导）", "人工打分请在配套 Excel 打分卡 Sheet2 E 列填写，Word 仅作会议审议框架。")
    c_rows = [
        [c.get("id"), c.get("dimension"), f"{round(float(c.get('weight', 0)) * 100)}%", c.get("fact"), c.get("audit_guide")]
        for c in (model.get("criteria") or [])
    ]
    _table(doc, ["编号", "评估维度", "参考权重", "公开线索汇总", "审厂验证要点"], c_rows, [1.5, 2.8, 1.8, 5.5, 5.8])

    _heading(doc, "四、现场审厂与资料验收清单（QA / 采购委员会）")
    fa_rows = [
        [a.get("id"), a.get("area"), a.get("check"), a.get("evidence")]
        for a in (model.get("audit_checklist") or [])
    ]
    _table(doc, ["编号", "审核领域", "现场必查动作", "对应公开线索"], fa_rows, [1.5, 2.6, 8.3, 5.0])

    core = payload.get("core_analysis") or {}
    forensics = core.get("supplier_forensics") or build_supplier_forensics(
        model, report=payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    ds_enabled = (payload.get("data_source") or {}).get("enabled_modules") or {}
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", True)
    )
    _heading(
        doc,
        "五、履约压力测试、资质履历与隐性关联（采购冲突/陪标）排查" if deep_on else "五、履约压力测试与资源核验（L3）",
        str(forensics.get("methodology") or "仅列示客观对比线索，评审打分权仍归属采购委员会。"),
    )
    st_rows = [
        [s.get("dimension"), s.get("severity"), f"{s.get('signal_a')} vs {s.get('signal_b')}", s.get("audit_action")]
        for s in (forensics.get("stress_checks") or [])
    ]
    if st_rows:
        _table(doc, ["履约压力维度", "关注级", "客观压力对照", "现场核验动作"], st_rows, [3.2, 2.0, 6.2, 6.0])
    if deep_on:
        cf_rows = [
            [c.get("target_entity"), c.get("relation_role"), c.get("conflict_type"), c.get("severity"), c.get("evidence_chain")]
            for c in (forensics.get("conflict_and_collusion") or [])
        ]
        if cf_rows:
            _table(doc, ["比对主体", "主体角色", "排查类型", "关注级", "股权/实控人/高管/同址同电证据链"], cf_rows, [4.2, 2.8, 3.0, 1.8, 5.6])
        qual = forensics.get("qual_summary") or {}
        bid = forensics.get("bidding_summary") or {}
        _table(
            doc,
            ["资质/标讯专项维度", "实采/核验摘要"],
            [
                ["高新证书 / 资质总量", f"高新 {qual.get('hitech_count', 0)} 条（{qual.get('hitech_latest', '-')}）｜资质总览 {qual.get('cert_total', '-')}"],
                ["公开中标/投标履历", f"标讯 {bid.get('bid_count', 0)} 条｜高频合作甲方：{bid.get('top_buyers', '-')}"],
                ["渠道披露核心客户", str(qual.get("top_customers") or "-")],
            ],
            [4.8, 12.6],
        )

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out
