"""Present stored supplier assessments without changing their source records or decisions."""

from __future__ import annotations

import re
from typing import Any, Mapping

ADMISSION_LABELS = {
    "RED_VETO": "须暂停准入并交由法务核查",
    "YELLOW_RESTRICT": "核验整改情况后附条件考察，必要时设定供货限额",
    "GREEN_OBSERVE": "建议进入现场审核，并复核近期涉诉进展",
    "GREEN_HISTORICAL_ONLY": "建议进入现场审核，较早的已结记录供参考",
    "GREEN_CLEAN": "已查询的公开记录中未见影响准入的事项，建议进入现场审核",
}
ADMISSION_VERDICTS = {
    "RED_VETO": "公开记录中有须暂停准入的事项，须由法务核查",
    "YELLOW_RESTRICT": "存在在列经营异常或近12个月新增行政处罚、被执行记录，须核验整改情况",
    "GREEN_OBSERVE": "当前及近12个月未见须暂停准入或附条件考察的事项，须复核近期涉诉进展",
    "GREEN_HISTORICAL_ONLY": "近12个月未见新增准入风险，较早的已结记录供参考",
    "GREEN_CLEAN": "已查询的当前及历史公开记录中未见异常或涉诉记录",
}

# Phrases emitted by earlier supplier report builders, limited to their derived prose fields.
_LEGACY_PHRASES = {
    "大型制造企业常规商事诉讼不作一票否决": "常规商事诉讼需核实对供货的影响，暂不据此排除供应商",
    "双轨风险准入门禁（绿灯通过）": "建议进入现场审核",
    "双轨风险准入门禁（黄灯限制）": "附条件考察",
    "供应商准入当前存续一票否决门禁": "须暂停准入的事项",
    "（绿灯通过红线门禁）": "",
    "[双轨门禁]": "[准入核查]",
    "【双轨门禁｜": "【准入核查｜",
    "[P0红线]": "[暂停准入]",
    "【P0红线｜": "【暂停准入｜",
    "刚性红线 0 项、黄灯限制 0 项": "须暂停准入的事项 0 项、需附条件考察的事项 0 项",
    "仅作背景参考，不误杀优质供应商": "供评审参考",
    "后续应推进现场审厂与样品验证，仅对近12个月常规未决涉诉做例行履约隔离复核": "安排现场审核及样品检测，核实近12个月未决诉讼是否影响供货",
    "推进现场审厂与样品验证，仅对近12个月常规未决涉诉做例行履约隔离复核": "安排现场审核及样品检测，核实近12个月未决诉讼是否影响供货",
    "不因历史陈案误杀优质供应商；常规抽核近12月核心知识产权/大额商事诉讼是否影响供货交付": "抽查近12个月的主要知识产权诉讼和大额商事诉讼，核实是否影响供货",
    "不因历史陈案误杀优质供应商": "将较早的已结事项列为评审参考",
    "结合当前/历史双轨风险时效分层、核心证照断证预警、履约压力核验与采购方利益冲突（剔除港股通/公募ETF等公开托管账户）及子公司风险穿透；评审打分权完全保留予采购委员会。": "核查当前及近12个月风险、较早的已结记录、证照有效期、履约能力和子公司风险。排查采购方利益冲突时排除港股通及公募 ETF 等托管账户。由采购委员会评分。",
    "推进驻厂审厂与证照续期核验": "安排现场审核并核验续证材料",
    "直接聚合工商、风险、经营、资质、渠道、工厂、招聘 7 大业务域多维原始数据，": "公开资料覆盖工商、司法与合规风险、经营、资质、渠道、工厂、招聘七类信息。",
    "已确认主体按当前存续/近12个月 vs 12个月前历史已结执行双轨风险门禁，避免历史陈案误杀优质供应商": "主体确认后，分别核查当前及近12个月风险与更早的已结记录",
    "（聚合多业务域：工商/双轨风险/经营榜单/资质证照效期/渠道/工厂/招聘/标讯）": "（工商、司法及合规风险、经营榜单、证照有效期、渠道、工厂、招聘及招投标）",
    "当前/近12月红线": "当前及近12个月准入风险",
    "严格执行当前/历史双轨风险门禁与证照断证预警，公开字段不替代委员会终审打分": "依据公开记录核查准入风险和证照有效期。采购委员会结合现场审核结果评分",
    "证照断证预警": "证照到期与续证情况",
    "核心证照效期与断证预警台账": "重要证照有效期及续证记录",
    "核心资质效期与断证预警": "重要证照到期与续证情况",
    "项证照断证/临期预警": "项证照即将到期或未见续证记录",
    "司法与双轨红线": "司法记录与准入条件",
    "高企/排污许可效期与断证预警": "高新技术企业认定和排污许可有效期",
    "已穿透比对采购方": "已比对采购方",
    "利益冲突命中 0 项": "发现利益冲突 0 项",
    "被执行记录均沉淀于 12 个月前历史区间": "被执行记录均在12个月以前",
    "所有口径局限与样本边界已统一收口至本附录，结论严格基于已返回客观数据与标注置信度。": "",
    "红灯一票否决预警": "须暂缓准入",
    "红灯一票否决": "须暂停准入",
    "红灯否决（": "须暂停准入（",
    "一票否决/暂缓准入": "暂缓准入并交由法务核查",
    "黄灯限制准入（近12月有新增风险）": "附条件考察",
    "黄灯限制准入": "附条件考察",
    "黄灯限制/整改复核后考察": "整改复核后考察",
    "黄灯附条件核验": "核验整改情况后考察",
    "黄灯限制（需核验整改）": "须核验整改情况",
    "黄灯限制（": "附条件考察（",
    "绿灯通过红线门禁（待驻厂打分）": "建议进入现场审核",
    "绿灯通过红线门禁（待审厂打分）": "建议进入现场审核",
    "绿灯通过（当前红线 0 ｜ 仅存历史已结）": "未见须暂停准入的事项，较早的已结记录供参考",
    "绿灯通过（仅存历史已结）": "建议进入现场审核",
    "绿灯清洁放行": "建议进入现场审核",
    "绿灯清洁（当前及历史无红线）": "已查询的公开记录中未见须暂停准入或附条件考察的事项",
    "临期+断证双重预警": "证照临期，同时有已过期未见续证记录",
    "断证预警（已过期未见续证）": "证照已过期，未见续证",
    "已过期断证预警": "证照已过期，未见续证",
    "证照效期与断证核验": "证照有效期与续证核验",
    "核心资质效期悬崖与断证预警": "重要证照到期与续证情况",
    "资质证照与断证预警": "证照到期与续证核验",
    "当前刚性/黄灯红线 0 项": "当前未见须暂停准入或附条件考察的事项",
    "1) 双轨风险红线门禁：严格区分当前存续/近12个月实质红线（失信/限高/在列异常/近12月处罚或被执行/欠税/自身破产被申请）与12个月前历史已结记录，避免因陈年旧案误杀优质供应商；": "分别核查当前及近12个月事项（失信、限高、在列异常、近期处罚或被执行、欠税、被申请破产）和更早且已结的记录。",
    "2) 资质断证预警：实时监测高企认定与排污许可有效期，对90日内临期及已过期未续证照强制标红提示；": "核对高新技术企业认定和排污许可的有效期，重点关注90日内到期及已过期且未见续证的证照。",
    "3) 透明打分权归属采购委员会：结合现场审厂、样品检测与商务报价由评审专家分项打分定标。": "采购委员会结合现场审核、样品检测和商务报价逐项评分，确定供应商。",
    "，防范合作期断证": "，确认供货期间证照有效",
    "当前红线 ": "当前及近12个月影响准入的事项 ",
    "当前硬红线 ": "当前须暂停准入的事项 ",
    "硬红线:": "须暂停准入的事项：",
    "黄灯:": "待核验事项：",
    "触发一票否决红线": "须暂停准入",
    "无显著历史红线": "公开记录中未见重大历史风险",
    "暂无司法红线命中": "已查询记录中未见暂停准入事项",
    "双轨涉诉动态与历史记录隔离核验": "近期诉讼进展与较早的已结记录",
    "双轨司法涉诉核验": "司法记录核查",
    "双轨司法涉诉与历史风险隔离": "近期及历史司法记录核查",
    "司法信用与双轨合规": "司法记录与合规情况",
    "供货证据与司法暴露": "产能和涉诉记录",
    "司法暴露触发人工核验门禁，不予供应商综合评级": "请采购和法务团队核实涉诉事项是否影响供货。本次未给出供应商综合评级",
    "当期信用底盘保持洁净，准入评审应以当期表现为准、避免历史陈案误杀": "准入评审以当前及近12个月的公开记录为主，较早的已结记录供参考",
    "，已过近12月红线窗口": "，距评估日超过12个月",
    "，不触发破产红线": "",
    "，不触发红线": "",
    "（不触发红线）": "",
    "，提示下游回款/坏账敞口": "，需核查下游回款及坏账风险",
    "，避免历史陈案误杀": "",
}
_GREEN_SUMMARY = re.compile(
    r"当前存续及近12个月未触发刚性或黄灯红线（12个月前历史已结记录 (\d+) 类仅作背景观察，绝不误杀优质供应商）"
)


def supplier_report_phrase(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    value = _GREEN_SUMMARY.sub(
        r"公开记录中未发现当前或近12个月须暂停准入或附条件考察的事项。12个月以前已结记录共 \1 类，供评审参考",
        value,
    )
    value = value.replace(
        "最终定标结合驻厂审核与委员会透明加权打分确认",
        "采购委员会结合现场审核结果和加权评分确定供应商",
    )
    value = re.sub(
        r"硬红线 (\d+) · 黄灯 (\d+) ｜ 12月前历史已结 (\d+) 类（不误杀）",
        r"须暂停准入 \1 项，需核验 \2 项。12个月以前已结记录 \3 类。",
        value,
    )
    for original, revised in _LEGACY_PHRASES.items():
        if original in value:
            value = value.replace(original, revised)
    return value


def supplier_admission_label(risk: Mapping[str, Any], fallback: str = "") -> str:
    """Read the stored decision code instead of inferring it from the rendered prose."""
    label = ADMISSION_LABELS.get(str(risk.get("admission_gate_code", "")))
    return label or supplier_report_phrase(risk.get("admission_gate_label") or risk.get("verdict") or fallback)


def _wording(row: Mapping[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    return {
        **row,
        **{field: supplier_report_phrase(row[field]) for field in fields if field in row},
    }


def _rows(rows: Any, fields: tuple[str, ...]) -> list[Any]:
    return [_wording(row, fields) if isinstance(row, Mapping) else row for row in rows or []]


def _present_risk_fields(container: Mapping[str, Any]) -> dict[str, Any]:
    output = dict(container)
    risk = container.get("risk_dual_track")
    if isinstance(risk, Mapping):
        revised = _wording(risk, ("admission_gate_label", "verdict"))
        code = str(risk.get("admission_gate_code") or "")
        if code in ADMISSION_LABELS:
            if "admission_gate_label" in revised:
                revised["admission_gate_label"] = ADMISSION_LABELS[code]
            if "verdict" in revised:
                revised["verdict"] = ADMISSION_VERDICTS[code]
        output["risk_dual_track"] = revised
    return output


def _present_risk_group(container: Mapping[str, Any]) -> dict[str, Any]:
    output = _present_risk_fields(container)
    peers = container.get("peer_comparison")
    if isinstance(peers, list):
        output["peer_comparison"] = [
            _present_risk_fields(row) if isinstance(row, Mapping) else row for row in peers
        ]
    return output


def present_supplier_model(model: Mapping[str, Any]) -> dict[str, Any]:
    display = _wording(model, ("banner_note", "verdict_level", "verdict_summary", "verdict_recommendation", "methodology_note"))
    for name, fields in (
        ("veto_checks", ("item", "status", "value")),
        ("criteria", ("dimension", "criterion", "fact", "audit_guide")),
        ("audit_checklist", ("area", "check", "evidence")),
        ("peer_comparison", ("dual_track_gate", "veto_status", "recommendation", "current_risk_display",
                             "historical_risk_display", "cert_expiry_level", "cert_expiry_display")),
    ):
        if name in model:
            display[name] = _rows(model[name], fields)
    return display


def present_supplier_certificates(certificates: Mapping[str, Any]) -> dict[str, Any]:
    display = _wording(certificates, ("warning_level", "warning_headline"))
    if "cert_records" in certificates:
        display["cert_records"] = _rows(certificates["cert_records"], ("alert_level", "action"))
    return display


def present_supplier_forensics(forensics: Mapping[str, Any]) -> dict[str, Any]:
    display = _wording(forensics, ("methodology",))
    fields_by_section = {
        "stress_checks": ("dimension", "signal_a", "signal_b", "audit_action"),
        "subsidiary_contagion": ("risk_flags",),
    }
    for name, fields in fields_by_section.items():
        if name in forensics:
            display[name] = _rows(forensics[name], fields)
    if isinstance(forensics.get("qual_summary"), Mapping):
        display["qual_summary"] = _wording(forensics["qual_summary"], ("cert_expiry_level",))
    return display


def present_supplier_report(report: Mapping[str, Any]) -> dict[str, Any]:
    """Copy the derived report wording used by the Word layout and metrics verifier."""
    display = _present_risk_fields(_wording(report, ("abstract", "summary")))
    for name, fields in (
        ("metrics", ("label", "hint", "value")),
        ("insights", ("feature", "evidence", "interpretation")),
        ("executive_highlights", ("title", "body")),
        ("data_insights", ("topic", "evidence", "conclusion", "sentence")),
    ):
        if name in report:
            display[name] = _rows(report[name], fields)
    if isinstance(report.get("executive_summary"), list):
        display["executive_summary"] = [supplier_report_phrase(item) for item in report["executive_summary"]]
    if isinstance(report.get("verdict"), Mapping):
        display["verdict"] = _wording(report["verdict"], ("level", "recommendation", "summary"))
    if isinstance(report.get("caliber"), Mapping):
        display["caliber"] = _wording(report["caliber"], ("match_type", "data_scope", "limit"))
    core = report.get("core_analysis")
    if isinstance(core, Mapping):
        revised = _present_risk_group(core)
        if isinstance(core.get("supplier_scorecard"), Mapping):
            revised["supplier_scorecard"] = _present_risk_group(core["supplier_scorecard"])
        display["core_analysis"] = revised
    return display
