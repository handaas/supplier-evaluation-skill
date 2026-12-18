#!/usr/bin/env python3
"""Generate 4-Sheet Transparent Weighted Supplier Scorecard Excel (.xlsx) for supplier-evaluation-skill."""
from __future__ import annotations

import math
import pathlib
import unicodedata
from typing import Any, Mapping, Sequence

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from supplier_eval_model import PEER_RUBRIC_WEIGHTS, build_supplier_scorecard_model
from supplier_report_language import (
    present_supplier_certificates, present_supplier_forensics, present_supplier_model,
    supplier_admission_label, supplier_report_phrase,
)
from supplier_forensics import build_supplier_forensics
from v2_visual_kit import sanitize_scope_copy


def _safe_excel(val: Any) -> Any:
    if isinstance(val, str):
        if len(val) > 1 and val[0] in ("=", "+", "-", "@"):
            return "'" + sanitize_scope_copy(val)
        return sanitize_scope_copy(val)
    return val


_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_RED_FILL = PatternFill("solid", fgColor="FFFEE2E2")
_AMBER_FILL = PatternFill("solid", fgColor="FFFEF3C7")
_GOOD_FILL = PatternFill("solid", fgColor="FFDCFCE7")
_INPUT_FILL = PatternFill("solid", fgColor="FFFFFBEB")

_HEADER_FONT = Font(name="PingFang SC", size=10, bold=True, color="FFFFFFFF")
_TITLE_FONT = Font(name="PingFang SC", size=13, bold=True, color="FF0B3768")
_SEC_FONT = Font(name="PingFang SC", size=11, bold=True, color="FF0B3768")
_BODY_FONT = Font(name="PingFang SC", size=10, color="FF1E293B")
_BOLD_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF0F172A")
_MUTED_FONT = Font(name="PingFang SC", size=9, color="FF64748B")

_THIN = Side(style="thin", color="FFCBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _vw(text: str) -> float:
    return sum(2.05 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _lines(text: str, width: float) -> int:
    if not text:
        return 1
    usable = max(8.0, width - 2.5)
    return max(1, sum(max(1, math.ceil((_vw(ln) * 1.08) / usable)) for ln in str(text).split("\n")))


def _banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    c1 = ws.cell(1, 1, title)
    c1.font = _TITLE_FONT
    c1.alignment = Alignment(vertical="center")
    c2 = ws.cell(2, 1, subtitle)
    c2.font = _MUTED_FONT
    c2.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 24
    return 4


def _write_table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    wrap_cols: set[int] | None = None,
    center_cols: set[int] | None = None,
    status_col: int | None = None,
) -> int:
    wrap_cols = wrap_cols or set()
    center_cols = center_cols or set()
    ws.row_dimensions[start_row].height = 26
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
        c = ws.cell(start_row, idx, h)
        c.fill = _NAVY_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    if not rows:
        ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=len(headers))
        c = ws.cell(start_row + 1, 1, "当前维度暂无明细记录（需现场/人工补充核验）。")
        c.fill = _ZEBRA_FILL
        c.font = _MUTED_FONT
        for idx in range(1, len(headers) + 1):
            ws.cell(start_row + 1, idx).border = _BORDER
        ws.row_dimensions[start_row + 1].height = 24
        return start_row + 3

    cur = start_row + 1
    for r_i, row in enumerate(rows):
        zebra = r_i % 2 == 1
        max_ln = 1
        for c_i, val in enumerate(row, start=1):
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
                    cell_val: Any = f"{num_txt}{' ' + unit if unit else ''}{f'（{coin}）' if coin else ''}".strip() or "-"
                else:
                    cell_val = "；".join(f"{k}: {v}" for k, v in val.items() if v not in (None, "", [], {})) or "-"
            elif isinstance(val, (list, tuple)):
                cell_val = "、".join(str(x) for x in val if x not in (None, "", [], {})) or "-"
            else:
                cell_val = sanitize_scope_copy(val) if (isinstance(val, str) and not val.startswith("=")) else (val if val is not None else "")
            cell = ws.cell(cur, c_i, cell_val)
            txt = str(cell.value)
            if status_col == c_i:
                if any(mark in txt for mark in ("暂停准入", "异常", "预警", "已过期", "未确认")):
                    cell.fill = _RED_FILL
                    cell.font = _BOLD_FONT
                elif "核验" in txt or "待" in txt:
                    cell.fill = _AMBER_FILL
                    cell.font = _BOLD_FONT
                else:
                    cell.fill = _GOOD_FILL if ("已确认" in txt or "为 0" in txt or "已披露" in txt) else (_ZEBRA_FILL if zebra else _WHITE_FILL)
                    cell.font = _BODY_FONT
            else:
                cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
                cell.font = _BOLD_FONT if c_i == 1 else _BODY_FONT
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(horizontal=horiz, vertical="top" if c_i in wrap_cols else "center", wrap_text=(c_i in wrap_cols))
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _lines(txt, widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(22, min(115, max_ln * 15 + 8))
        cur += 1
    return cur + 1


def build_supplier_workbook(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    """Write 4-Sheet Transparent Weighted Supplier Evaluation Scorecard Excel (.xlsx)."""
    core = payload.get("core_analysis") or {}
    model = core.get("supplier_scorecard") or build_supplier_scorecard_model(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    model = present_supplier_model(model)
    wb = openpyxl.Workbook()

    criteria = list(model.get("criteria") or [])
    c_start = 5
    c_end = max(c_start, c_start + len(criteria) - 1)

    # Sheet 1: 供应商准入评审总览
    ws1 = wb.active
    ws1.title = "供应商准入评审总览"
    r = _banner(ws1, 4, f"{model['subject_name']} · 供应商准入评估", model["banner_note"])
    ws1.cell(r, 1, "一、准入建议与加权评分").font = _SEC_FONT
    r += 1
    redline_triggered = any(bool(v.get("triggered")) for v in (model.get("veto_checks") or []))
    risk_dual = payload.get("risk_dual_track") or model.get("risk_dual_track") or core.get("risk_dual_track") or {}
    cert_exp = present_supplier_certificates(payload.get("cert_expiry") or model.get("cert_expiry") or core.get("cert_expiry") or {})
    sum_rows = [
        ["主体确认状态", model.get("confirm_reason"), "当前核心定性", model.get("verdict_level")],
        ["建议准入动作", model.get("verdict_recommendation"), "准入核查结果", supplier_admission_label(risk_dual, "须暂停准入" if redline_triggered else "须完成现场审核和采购评审")],
        ["证照有效期及续证", f"{cert_exp.get('warning_level', '-')}：{cert_exp.get('warning_headline', '-')}" if cert_exp else "未披露", "资质认证与企业资质", f"证书总览 {cert_exp.get('total_certificates', '-')} 项 ｜ 企业资质 {cert_exp.get('enterprise_qual_total', 0)} 项" if cert_exp else "-"],
        ["权重配置校验(应=100%)", f"=SUM('可编辑透明加权打分卡'!D{c_start}:D{c_end})", "已完成人工评分数", f"=COUNT('可编辑透明加权打分卡'!E{c_start}:E{c_end})&\"/\"&COUNTA('可编辑透明加权打分卡'!A{c_start}:A{c_end})"],
        ["加权得分汇总(仅人工完成后生效)", f"=IF(COUNT('可编辑透明加权打分卡'!E{c_start}:E{c_end})=COUNTA('可编辑透明加权打分卡'!A{c_start}:A{c_end}),SUM('可编辑透明加权打分卡'!F{c_start}:F{c_end}),\"尚有未评分项，请先完成Sheet2 E列人工核验打分\")", "模型原则", model.get("methodology_note")],
    ]
    r = _write_table(ws1, r, ["总览指标", "数值 / 动态公式", "总览指标", "数值 / 说明"], sum_rows, [26, 44, 24, 54], wrap_cols={2, 4})
    ws1.cell(r - 3, 2).number_format = "0.0%"
    ws1.cell(r, 1, "二、供应商工商登记与公开信息").font = _SEC_FONT
    r += 1
    prof_rows = [[k, v] for k, v in (model.get("profile") or {}).items()]
    _write_table(ws1, r, ["档案字段", "内容（平台/工商公开口径）"], prof_rows, [26, 62], wrap_cols={2})
    ws1.freeze_panes = "A6"

    # Sheet 2: 可编辑透明加权打分卡
    ws2 = wb.create_sheet("可编辑透明加权打分卡")
    _banner(
        ws2,
        8,
        f"{model['subject_name']} · 采购委员会可编辑透明加权打分卡",
        "规则：D列权重可按企业品类自调（总和100%）；E列浅黄底由评委线下审厂后手动选 1-5 分，F列自动折算百分制贡献（未打分绝不赋分）。",
    )
    headers2 = ["编号", "评估维度", "考核要点", "权重", "人工审厂打分(1-5)", "加权得分(满分100×权重)", "公开线索与事实", "现场核验指导"]
    widths2 = [10, 18, 28, 12, 18, 22, 34, 36]
    ws2.row_dimensions[4].height = 28
    for idx, (h, w) in enumerate(zip(headers2, widths2), start=1):
        ws2.column_dimensions[get_column_letter(idx)].width = w
        c = ws2.cell(4, idx, h)
        c.fill = _NAVY_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER

    for idx, crit in enumerate(criteria):
        rr = c_start + idx
        zebra = idx % 2 == 1
        vals = [
            crit.get("id"),
            crit.get("dimension"),
            crit.get("criterion"),
            crit.get("weight", 0.0),
            None,  # E列刻意留空，待采购/QA人工核验录入1-5分
            f'=IF(E{rr}="","待核验",ROUND(D{rr}*E{rr}*20,2))',
            crit.get("fact"),
            crit.get("audit_guide"),
        ]
        for c_i, val in enumerate(vals, start=1):
            cell = ws2.cell(rr, c_i, val)
            cell.fill = _INPUT_FILL if c_i in (4, 5) else (_ZEBRA_FILL if zebra else _WHITE_FILL)
            cell.font = _BOLD_FONT if c_i in (1, 5, 6) else _BODY_FONT
            cell.border = _BORDER
            horiz = "center" if c_i in (1, 4, 5, 6) else "left"
            cell.alignment = Alignment(horizontal=horiz, vertical="center" if c_i < 7 else "top", wrap_text=(c_i in (3, 7, 8)))
            if c_i == 4:
                cell.number_format = "0%"
        ws2.row_dimensions[rr].height = 36

    tot_r = c_start + len(criteria)
    ws2.cell(tot_r, 1, "合计").font = _BOLD_FONT
    ws2.cell(tot_r, 3, "权重校验 & 已完成加权得分").font = _BOLD_FONT
    w_tot = ws2.cell(tot_r, 4, f"=SUM(D{c_start}:D{c_end})")
    w_tot.number_format = "0%"
    w_tot.font = _BOLD_FONT
    ws2.cell(tot_r, 5, f'=COUNT(E{c_start}:E{c_end})&" 项已评"').font = _BOLD_FONT
    ws2.cell(tot_r, 6, f'=SUM(F{c_start}:F{c_end})').font = _BOLD_FONT
    for c_i in range(1, 9):
        c = ws2.cell(tot_r, c_i)
        c.fill = _ZEBRA_FILL
        c.border = _BORDER
        c.alignment = Alignment(horizontal="center" if c_i in (1, 4, 5, 6) else "left", vertical="center")
    ws2.row_dimensions[tot_r].height = 26

    if criteria:
        dv = DataValidation(type="list", formula1='"1,2,3,4,5"', allow_blank=True)
        ws2.add_data_validation(dv)
        dv.add(f"E{c_start}:E{c_end}")
    ws2.freeze_panes = "A5"

    # Sheet 3: 准入条件与合规核查（含双轨风险分层与断证预警）
    ws3 = wb.create_sheet("准入条件与合规核查")
    r = _banner(
        ws3,
        5,
        f"{model['subject_name']} · 准入风险及证照核查",
        "分别核查当前及近12个月的风险事项、更早的已结记录、高新技术企业认定以及排污许可有效期。",
    )
    ws3.cell(r, 1, "一、准入条件逐项核查").font = _SEC_FONT
    r += 1
    v_rows = [
        [
            v.get("item"),
            v.get("status"),
            v.get("value"),
            "须暂停准入" if v.get("tier") == "hard_veto" else ("附条件考察" if v.get("tier") == "yellow_light" else ("证照效期核验" if v.get("tier") == "cert_expiry" else "常规观察")),
            "必须复核原件并走法务特批" if v.get("triggered") else ("须核验整改/续证进度" if v.get("yellow_triggered") else "按常规尽调保留底稿"),
        ]
        for v in (model.get("veto_checks") or [])
    ]
    r = _write_table(ws3, r, ["核查项", "状态判定", "公开记录摘要", "核查类别", "复核要求"], v_rows, [26, 24, 42, 20, 30], wrap_cols={3, 5}, center_cols={2, 4}, status_col=2)

    ws3.cell(r, 1, f"二、风险时效分层明细（切分点：{risk_dual.get('cutoff_date', '-')} ｜ 当前/近12月 vs 12月前历史已结）").font = _SEC_FONT
    r += 1
    dt_rows = []
    for it in (risk_dual.get("current_items") or []):
        tier = it.get("redline_tier") or "observe"
        t_lbl = "须暂停准入" if tier == "hard_veto" else ("附条件考察" if tier == "yellow_light" else "近期常规观察")
        dt_rows.append(["当前存续 / 近12月", it.get("category", "-"), t_lbl, str(it.get("count", "-")), supplier_report_phrase(it.get("label", "-"))])
    for it in (risk_dual.get("historical_items") or []):
        dt_rows.append(["12月前历史已结", it.get("category", "-"), "已结记录供参考", str(it.get("count", "-")), supplier_report_phrase(it.get("label", "-"))])
    if not dt_rows:
        dt_rows.append(["已查询的当前及历史范围", "全维度核查", "未发现相关风险", "0", "当前存续及历史公开风险维度均未检出异常或涉诉记录"])
    r = _write_table(ws3, r, ["时效分层", "风险类别", "准入定级", "计数", "客观说明与处理原则"], dt_rows, [20, 24, 20, 10, 56], wrap_cols={5}, center_cols={1, 3, 4}, status_col=3)

    ws3.cell(r, 1, f"三、重要证照有效期及续证记录（基准日：{cert_exp.get('ref_date', '-')}）").font = _SEC_FONT
    r += 1
    ce_rows = [
        [rec.get("cert_type", "-"), rec.get("cert_id", "-"), rec.get("authority", "-"), f"{rec.get('publish_date', '-')} 至 {rec.get('expire_date', '-')}", f"{rec.get('alert_level', '-')}（{rec.get('days_display', '-')}）"]
        for rec in (cert_exp.get("cert_records") or [])
    ]
    r = _write_table(ws3, r, ["证照类型", "证书编号", "发证/认定机关", "有效期区间", "有效期及续证情况"], ce_rows, [20, 26, 28, 26, 30], wrap_cols={3, 5}, center_cols={4, 5}, status_col=5)

    ws3.cell(r, 1, "四、风险维度全量分项计次").font = _SEC_FONT
    r += 1
    rd_rows = [[x.get("风险维度"), x.get("记录数")] for x in (model.get("risk_rows") or [])]
    _write_table(ws3, r, ["风险维度", "公开记录数"], rd_rows, [26, 18], center_cols={2})
    ws3.freeze_panes = "A5"

    # Sheet 4: 产能产线与渠道供货线索
    ws4 = wb.create_sheet("产能产线与渠道供货线索")
    r = _banner(ws4, 4, f"{model['subject_name']} · 工厂产线线索、渠道网络与现场审厂清单", "重要提示：平台返回产线、设备与账期字段仅作线索，不能直接背书真实供货能力。")
    ws4.cell(r, 1, "一、工厂平台能力线索").font = _SEC_FONT
    r += 1
    fc_rows = [[k, v] for k, v in (model.get("factory_clues") or {}).items()]
    r = _write_table(ws4, r, ["工厂平台字段", "返回线索"], fc_rows, [26, 62], wrap_cols={2})
    ws4.cell(r, 1, "二、渠道生态公开字段").font = _SEC_FONT
    r += 1
    ch_rows = [[k, v] for k, v in (model.get("channel_facts") or {}).items()]
    r = _write_table(ws4, r, ["渠道字段", "返回事实"], ch_rows, [26, 62], wrap_cols={2})
    ws4.cell(r, 1, "三、驻厂审核必查清单").font = _SEC_FONT
    r += 1
    fa_rows = [[x.get("id"), x.get("area"), x.get("check"), x.get("evidence")] for x in (model.get("audit_checklist") or [])]
    _write_table(ws4, r, ["编号", "审计领域", "现场审核要点", "关联公开线索"], fa_rows, [12, 20, 46, 36], wrap_cols={3, 4}, center_cols={1})
    ws4.freeze_panes = "A5"

    # Sheet 5: 履约能力与关联核查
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
    buyer_on = bool(
        forensics.get("buyer_conflict_enabled")
        if "buyer_conflict_enabled" in forensics
        else ds_enabled.get("buyer_conflict_enabled", True)
    )
    forensics = present_supplier_forensics(forensics)
    fkpis = forensics.get("summary_kpis") or {}
    ws5 = wb.create_sheet("履约能力与关联核查" if deep_on else "履约能力与资源核验")
    r = _banner(
        ws5,
        5,
        f"{model['subject_name']} · 供应商履约能力核查" + ("、资质中标履历及关联冲突排查" if deep_on else ""),
        sanitize_scope_copy(forensics.get("methodology") or "评审打分权仍由采购委员会保留于 Sheet2 E列。"),
    )

    ws5.cell(r, 1, "一、履约能力与供货资源核查").font = _SEC_FONT
    r += 1
    s_rows = [
        [_safe_excel(s.get("dimension")), _safe_excel(s.get("severity")), _safe_excel(s.get("signal_a")), _safe_excel(s.get("signal_b")), _safe_excel(s.get("audit_action"))]
        for s in (forensics.get("stress_checks") or [])
    ]
    r = _write_table(ws5, r, ["承压维度", "关注级", "产能/经营表象", "风险/受限对比", "建议驻厂/核验动作"], s_rows, [24, 14, 28, 30, 42], wrap_cols={3, 4, 5}, center_cols={2}, status_col=2)

    if deep_on:
        sec2_title = (
            f"二、采购方利益冲突与同行疑似陪标关联排查（已核查 {fkpis.get('probed_entities', 0)} 家实体）"
            if buyer_on
            else f"二、历史合作甲方与同行疑似关联排查（已核查 {fkpis.get('probed_entities', 0)} 家实体）"
        )
        ws5.cell(r, 1, sec2_title).font = _SEC_FONT
        r += 1
        cf_rows = [
            [_safe_excel(c.get("target_entity")), _safe_excel(c.get("relation_role")), _safe_excel(c.get("conflict_type")), _safe_excel(c.get("severity")), _safe_excel(c.get("evidence_chain"))]
            for c in (forensics.get("conflict_and_collusion") or [])
        ]
        r = _write_table(ws5, r, ["对比主体", "角色定位", "冲突/合规排查类别", "关注级", "股权/实控人/高管/同址同电证据链"], cf_rows, [28, 18, 22, 14, 54], wrap_cols={1, 5}, center_cols={2, 4}, status_col=4)

        ws5.cell(r, 1, "三、资质证照效期、中标履历及核心子公司风险传导").font = _SEC_FONT
        r += 1
        qual = forensics.get("qual_summary") or {}
        bid = forensics.get("bidding_summary") or {}
        qb_rows = [
            ["高新技术企业认定", _safe_excel(f"{qual.get('hitech_count', 0)} 项（有效 {qual.get('hitech_active_count', 0)} 项；最新：{qual.get('hitech_latest', '-')}）"), "公开资质统计总数", _safe_excel(f"{qual.get('cert_total', '-')} 项（企业资质 {qual.get('enterprise_qual_total', 0)} 项）"), _safe_excel(f"续证情况：{qual.get('cert_expiry_level', '-')}（{qual.get('cert_expiry_headline', '-')}）")],
            ["排污许可与体系认证", _safe_excel(qual.get("pollution_status", "-")), "渠道披露核心客户", _safe_excel(qual.get("top_customers", "-")), "现场审厂须核验临期续证受理回执与实际生产基地排污许可"],
            ["历史中标/招投标条数", str(bid.get("bid_count", 0)), "频繁合作甲方", _safe_excel(bid.get("top_buyers", "-")), "结合历史标讯交叉核验行业供货匹配度"],
        ]
        r = _write_table(ws5, r, ["专项指标", "结果", "关联维", "统计/分布", "核查备注"], qb_rows, [22, 28, 18, 30, 44], wrap_cols={2, 4, 5})

        sub_rows = [
            [_safe_excel(x.get("name")), _safe_excel(x.get("ratio")), _safe_excel(x.get("status")), _safe_excel(x.get("risk_score")), _safe_excel(x.get("risk_flags"))]
            for x in (forensics.get("subsidiary_contagion") or [])
        ]
        _write_table(ws5, r, ["核心被投子公司", "持股比例", "经营状态", "风险评分", "司法与执行记录"], sub_rows, [32, 16, 16, 14, 52], wrap_cols={1, 5}, center_cols={2, 3, 4}, status_col=3)
    ws5.freeze_panes = "A5"

    # Dedicated Sheet: 多候选供应商横向比选总表 (when --peer-suppliers is provided)
    peer_comp = list(model.get("peer_comparison") or core.get("peer_comparison") or [])
    if len(peer_comp) >= 2:
        ws_cmp = wb.create_sheet("多候选供应商横向比选总表")
        r_c = _banner(
            ws_cmp,
            19,
            f"{model['subject_name']} 等 {len(peer_comp)} 家候选供应商横向比选总表",
            "候选供应商按统一标准核查准入风险和证照有效期，综合得分由 D 列计算。评分权重为司法合规30%、注册资本及榜单15%、证照资质20%、工厂产线15%、渠道与投标10%、经营稳定性10%。",
        )
        headers_cmp = [
            "排名", "角色", "供应商名称", "加权基准总分", "准入核查结果",
            "当前/近12月风险", "12月前历史已结（背景）", "资质总量与高新", "证照有效期及续证",
            "注册资本与权威榜单", "工厂产线/渠道履历", "定标建议",
            "司法合规(30%)", "资本背书(15%)", "资质效期(20%)", "工厂产线(15%)", "渠道标讯(10%)", "稳健活力(10%)", "综合定级",
        ]
        widths_cmp = [10, 14, 30, 14, 28, 28, 28, 24, 30, 26, 32, 22, 13, 13, 13, 13, 13, 13, 16]
        ws_cmp.row_dimensions[r_c].height = 28
        for idx, (h, w) in enumerate(zip(headers_cmp, widths_cmp), start=1):
            ws_cmp.column_dimensions[get_column_letter(idx)].width = w
            c = ws_cmp.cell(r_c, idx, h)
            c.fill = _NAVY_FILL
            c.font = _HEADER_FONT
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = _BORDER
        cur_r = r_c + 1
        for p_idx, p in enumerate(peer_comp):
            sub = p.get("sub_scores") or {}
            vetoed = bool(p.get("veto_triggered"))
            yellowed = bool(p.get("yellow_triggered"))
            zebra = p_idx % 2 == 1
            formula_total = (
                f"=ROUND(M{cur_r}*0.30+N{cur_r}*0.15+O{cur_r}*0.20+P{cur_r}*0.15+Q{cur_r}*0.10+R{cur_r}*0.10,1)"
                if p.get("weighted_score") is not None else "待补证据"
            )
            row_vals = [
                p.get("rank", f"第 {p_idx + 1} 名"),
                p.get("role", "候选对比商"),
                _safe_excel(p.get("name", "-")),
                formula_total,
                _safe_excel(p.get("veto_status", "-")),
                _safe_excel(p.get("current_risk_display", "-")),
                _safe_excel(p.get("historical_risk_display", "-")),
                _safe_excel(p.get("hitech_cert_display", "-")),
                _safe_excel(f"[{p.get('cert_expiry_level', '-')}] {p.get('cert_expiry_display', '-')}"),
                _safe_excel(f"{p.get('registered_capital', '-')} ｜ {p.get('rankings_display', '-')}"),
                _safe_excel(p.get("factory_channel_display", "-")),
                _safe_excel(p.get("recommendation", "-")),
                float(sub.get("compliance_credit", 0)),
                float(sub.get("capital_tenure", 0)),
                float(sub.get("qualification", 0)),
                sub.get("factory_capacity"),
                float(sub.get("channel_bidding", 0)),
                float(sub.get("stability", 0)),
                _safe_excel(p.get("dual_track_gate", "-")),
            ]
            max_ln = 1
            for c_i, val in enumerate(row_vals, start=1):
                cell = ws_cmp.cell(cur_r, c_i, val)
                if c_i in (5, 12, 19) and vetoed:
                    cell.fill = _RED_FILL
                    cell.font = _BOLD_FONT
                elif c_i in (5, 12, 19) and yellowed:
                    cell.fill = _AMBER_FILL
                    cell.font = _BOLD_FONT
                elif c_i == 9 and (p.get("expiring_90d_count") or p.get("expired_unrenewed_count")):
                    cell.fill = _AMBER_FILL
                    cell.font = _BOLD_FONT
                elif c_i in (5, 12) and not vetoed and p_idx == 0:
                    cell.fill = _GOOD_FILL
                    cell.font = _BOLD_FONT
                elif vetoed:
                    cell.fill = _RED_FILL
                    cell.font = _BOLD_FONT if c_i in (1, 3, 4) else _BODY_FONT
                else:
                    cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
                    cell.font = _BOLD_FONT if c_i in (1, 3, 4, 12) else _BODY_FONT
                if c_i == 4 or (13 <= c_i <= 18):
                    cell.number_format = "0.0"
                horiz = "center" if c_i in (1, 2, 4, 5, 12, 19) or (13 <= c_i <= 18) else "left"
                wrap = c_i in (3, 5, 6, 7, 8, 9, 10, 11, 12)
                cell.alignment = Alignment(horizontal=horiz, vertical="top" if wrap else "center", wrap_text=wrap)
                cell.border = _BORDER
                if wrap:
                    max_ln = max(max_ln, _lines(str(val), widths_cmp[c_i - 1]))
            ws_cmp.row_dimensions[cur_r].height = max(24, min(100, max_ln * 15 + 8))
            cur_r += 1
        ws_cmp.freeze_panes = "D5"

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return out
