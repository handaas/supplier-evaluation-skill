#!/usr/bin/env python3
"""Executive Conclusion Synthesis Engine for supplier-evaluation-skill (Severity x Confidence ranked, sample-gated)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_SEV_WEIGHT = {
    "P0红线": 100.0,
    "P0阻断": 100.0,
    "高关注": 86.0,
    "合规核查(控股/管理)": 82.0,
    "合规核查(集团关联)": 74.0,
    "合规核查": 74.0,
    "中关注": 66.0,
    "核心发现": 58.0,
    "样本观察": 48.0,
    "提示参考": 42.0,
}

_PROTECTED_PHRASES = (
    "未提供当事人角色",
    "未按事件去重",
    "跨产品数量不可相加",
    "不代表独立案件数",
    "负面舆情提示",
    "主体未确认",
    "未返回下游行业",
    "不作违法定性",
    "采购侧统计为空，不能据此宣称该企业存在采购需求",
)

_PROTECTED_FEATURES = (
    "司法记录核验",
    "关联投资与司法暴露",
    "扩张活动与司法暴露",
    "扩张活动交叉线索",
    "采购与中标角色区分",
    "负面舆情提示",
)

_GAP_PREFIXES = ("主体解析受阻", "数据缺口", "数据状态", "输入未唯一")

_HEDGE_ONLY_RE = re.compile(
    r"(仅描述|仅表示|仅为|仅说明|仅按|不能据此|不代表|不等同|不直接|不作|不推断|不足以)"
)
_ACTION_RE = re.compile(r"(建议|优先|应当|核查|核验|跟进|重点|立即|纳入|锁定|预警|排查|切入|拓展)")


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    return " ".join(str(v).split()) or default


def _num(v: Any) -> Optional[float]:
    if v in (None, "", "-", "—") or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group(0)) if m else None


def _is_blocked_or_empty(report: Mapping[str, Any]) -> bool:
    subj = report.get("subject") or {}
    ds = report.get("data_source") or {}
    qr = ds.get("quality_report") or {}
    if subj.get("blocked_reason") or subj.get("requires_confirmation") or ds.get("blocked_reason"):
        return True
    if subj.get("resolved") is False:
        return True
    if "populated_sections" in qr and int(qr.get("populated_sections") or 0) == 0:
        return True
    return False


def _pagination_gate(report: Mapping[str, Any]) -> Dict[str, Any]:
    """Compute sample-size gate and truncation status from pagination + data_hygiene."""
    ds = report.get("data_source") or {}
    pag = ds.get("pagination") or {}
    hyg = ds.get("data_hygiene") or {}
    truncated: List[Tuple[str, int, int]] = []
    max_total = 0
    total_fetched = 0
    items = pag.items() if isinstance(pag, Mapping) else []
    for lbl, info in items:
        if not isinstance(info, Mapping):
            continue
        f = int(info.get("fetched") or info.get("count") or 0)
        t = int(info.get("total") or 0)
        total_fetched += f
        max_total = max(max_total, t)
        if t > f and f > 0:
            truncated.append((str(lbl), f, t))
    clean_n = int(hyg.get("clean_records") or hyg.get("clean_rows") or hyg.get("raw_records") or hyg.get("raw_total") or total_fetched or 0)
    small_truncated = any(f < 30 and t > f for _, f, t in truncated)
    return {
        "clean_n": clean_n,
        "max_total": max_total,
        "truncated": truncated,
        "small_truncated": small_truncated,
    }


def _detail_conf(sample_n: int, gate: Mapping[str, Any], *, is_stats: bool = False, is_l4: bool = False) -> Tuple[str, float]:
    if is_l4:
        return "高置信(多维交叉核验)", 1.0
    if is_stats:
        return "高置信(全量统计)", 0.95
    trunc = gate.get("truncated") or []
    if sample_n >= 30:
        return f"中置信(样本{sample_n}条)", 0.85
    if trunc and sample_n > 0:
        lbl, f, t = trunc[0]
        return f"样本观察({f}/{t}条，可扩样复核)", 0.68
    if sample_n > 0:
        return f"样本观察(样本{sample_n}条)", 0.72
    return "线索观察(待补采)", 0.60


def _mk(
    severity: str,
    confidence: str,
    conf_score: float,
    layer: str,
    headline: str,
    evidence: str,
    action: str,
) -> Dict[str, Any]:
    sev = severity.strip() or "核心发现"
    w = _SEV_WEIGHT.get(sev, 52.0) * max(0.5, min(1.0, conf_score))
    act = action.strip().rstrip("。")
    if not act.startswith("建议"):
        act = "建议" + act
    hl = headline.strip().rstrip("。")
    ev = evidence.strip().rstrip("。")
    return {
        "severity": sev,
        "confidence": confidence,
        "score": round(w, 1),
        "layer": layer,
        "headline": hl,
        "evidence": ev,
        "action": act + "。",
        "summary_line": f"【{sev}｜{confidence}】{hl}；{act}。",
    }


def _apply_conclusions(
    report: Dict[str, Any],
    forensics_key: str,
    findings: List[Dict[str, Any]],
    *,
    consolidated_limit_note: str = "",
) -> Dict[str, Any]:
    if not findings:
        return report

    # Deduplicate by headline prefix and rank by severity * confidence
    seen: set[str] = set()
    uniq: List[Dict[str, Any]] = []
    for item in sorted(findings, key=lambda x: (-float(x.get("score") or 0), x.get("headline", ""))):
        key = re.sub(r"\s+", "", item.get("headline", ""))[:26]
        if not key or key in seen:
            continue
        seen.add(key)
        uniq.append(item)

    top = uniq[:6]
    for idx, item in enumerate(top, 1):
        item["rank"] = idx

    # Store structured conclusions under forensics (never affects quality_report section count)
    core = report.setdefault("core_analysis", {})
    fobj = core.get(forensics_key)
    if isinstance(fobj, dict):
        fobj["synthesized_conclusions"] = top
    else:
        report["synthesized_conclusions"] = top

    # 1. Wire executive_summary: preserve leading gap lines, then Top 5 ranked conclusions
    existing_exec = list(report.get("executive_summary") or [])
    gap_lines = [str(x) for x in existing_exec if any(str(x).startswith(p) for p in _GAP_PREFIXES)]
    new_exec = gap_lines + [c["summary_line"] for c in top[:5]]
    report["executive_summary"] = list(dict.fromkeys(new_exec))

    # 2. Wire insights: prepend actionable forensic insights + retain protected compliance insights
    old_insights = [x for x in (report.get("insights") or []) if isinstance(x, Mapping)]
    protected: List[Dict[str, Any]] = []
    other_informative: List[Dict[str, Any]] = []
    for ins in old_insights:
        feat = str(ins.get("feature") or "")
        blob = f"{feat} {ins.get('evidence', '')} {ins.get('interpretation', '')}"
        if feat in _PROTECTED_FEATURES or any(p in blob for p in _PROTECTED_PHRASES):
            protected.append(dict(ins))
        elif _ACTION_RE.search(str(ins.get("interpretation") or "")) and not _HEDGE_ONLY_RE.search(str(ins.get("interpretation") or "")):
            other_informative.append(dict(ins))

    synth_insights: List[Dict[str, Any]] = [
        {
            "feature": f"[{c['severity']}] {c['layer']}",
            "evidence": f"{c['evidence']}（{c['confidence']}）。",
            "interpretation": f"{c['headline']}；{c['action']}",
        }
        for c in top[:5]
    ]
    report["insights"] = synth_insights + protected + other_informative[:2]

    # 3. Consolidate boundary disclaimer once in caliber.limit
    caliber = report.get("caliber")
    if isinstance(caliber, dict):
        gate = _pagination_gate(report)
        extra_bits: List[str] = []
        if consolidated_limit_note and consolidated_limit_note not in str(caliber.get("limit") or ""):
            extra_bits.append(consolidated_limit_note)
        if gate["small_truncated"]:
            lbl, f, t = gate["truncated"][0]
            gate_txt = f"采样边界提示：{lbl}当前仅采集 {f}/{t} 条，明细级规律标注为「样本观察」，如需全量统计可扩大分页采样范围复核。"
            if "采样边界提示" not in str(caliber.get("limit") or ""):
                extra_bits.append(gate_txt)
        if extra_bits:
            caliber["limit"] = (str(caliber.get("limit") or "").rstrip("；。") + "；" + "；".join(extra_bits)).lstrip("；")

    return report


def _extract_findings(report: Mapping[str, Any]) -> List[Dict[str, Any]]:
    core = report.get("core_analysis") or {}
    f = core.get("supplier_forensics") or {}
    sc = core.get("supplier_scorecard") or {}
    gate = _pagination_gate(report)
    out: List[Dict[str, Any]] = []

    vetos = [v for v in (sc.get("veto_checks") or []) if isinstance(v, Mapping) and v.get("triggered")]
    if vetos:
        conf, cs = _detail_conf(0, gate, is_stats=True)
        out.append(_mk(
            "P0红线", conf, cs, "供应商准入一票否决门禁",
            f"触发 {len(vetos)} 项准入红线门禁：{'；'.join(str(v.get('item') or v.get('name')) for v in vetos[:3])}",
            f"当前定性：{sc.get('verdict_level', '-')}",
            "暂停自动准入流程，由采购合规与法务联合核验结案及履约保障方案后方可特批",
        ))

    confs = list(f.get("conflict_and_collusion") or [])
    if confs:
        conf, cs = _detail_conf(len(confs), gate, is_l4=True)
        out.append(_mk(
            "高关注", conf, cs, "采购方利益冲突与陪标排查",
            f"检出 {len(confs)} 项隐性关联/利益冲突线索（首项：{confs[0].get('target_entity') or confs[0].get('entity_a')}）",
            f"证据链：{confs[0].get('evidence_chain') or confs[0].get('evidence') or confs[0].get('chain') or '-'}",
            "立即移交内审廉洁合规部门核查采购回避与同行陪标嫌疑",
        ))

    stress = list(f.get("stress_checks") or [])
    for st in stress[:2]:
        conf, cs = _detail_conf(0, gate, is_stats=True)
        out.append(_mk(
            str(st.get("severity") or "中关注"), conf, cs, str(st.get("dimension") or "履约压力核验"),
            f"{st.get('dimension', '履约核验')}：{st.get('signal_b') or st.get('finding') or '-'}",
            f"对照：{st.get('signal_a', '-')}",
            str(st.get("audit_action") or st.get("action") or "在 Excel 透明加权打分卡中补充现场审厂分并核验账期承受能力"),
        ))

    subs = [s for s in (f.get("subsidiary_contagion") or []) if isinstance(s, Mapping) and s.get("has_contagion")]
    if subs:
        conf, cs = _detail_conf(len(subs), gate, is_l4=True)
        out.append(_mk(
            "高关注", conf, cs, "供应商关联子公司风险传导",
            f"穿透 {len(f.get('subsidiary_contagion') or [])} 家子公司，检出 {len(subs)} 家存在司法风险暴露（首家：{subs[0].get('name')}）",
            f"暴露信号：{subs[0].get('risk_flags', '-')}",
            "确认实际签约及生产交付主体与涉诉子公司法律隔离，并在合同中增设连带违约保护条款",
        ))

    peers = list(sc.get("peer_comparison") or core.get("peer_comparison") or [])
    if len(peers) >= 2:
        conf, cs = _detail_conf(len(peers), gate, is_stats=True)
        top_p = peers[0]
        veto_n = sum(1 for p in peers if p.get("veto_triggered"))
        out.append(_mk(
            "核心发现", conf, cs, "多候选供应商横向比选结论",
            f"共完成 {len(peers)} 家候选供应商同口径比选，首推「{top_p.get('name')}」（基准分 {top_p.get('weighted_score')} 分，{top_p.get('veto_status')}），红线触发 {veto_n} 家",
            "按同一 6 维加权基准规则与一票否决门禁横向对比注册资本、高新/资质数、司法涉诉与工厂渠道信号",
            "依据多候选供应商横向比选总表优先安排前两名入围驻厂审核，红线触发主体暂缓准入",
        ))

    qs = f.get("qual_summary") or {}
    bs = f.get("bidding_summary") or {}
    if qs or bs:
        conf, cs = _detail_conf(0, gate, is_l4=True)
        raw_custs = [c.strip() for c in str(qs.get("top_customers") or "").split("、") if c.strip() and c.strip() != "-"]
        if len(raw_custs) > 3:
            cust_disp = "、".join(raw_custs[:3]) + f" 等 {len(raw_custs)} 家"
        elif raw_custs:
            cust_disp = "、".join(raw_custs)
        else:
            cust_disp = "-"
        out.append(_mk(
            "核心发现", conf, cs, "资质与历史中标履约背书",
            f"核验高企认证 {qs.get('hitech_count', 0)} 条，近样本招投标 {bs.get('bid_count', 0)} 条，代表下游客户涵盖：{cust_disp}",
            f"核查关联主体 {int((f.get('summary_kpis') or {}).get('probed_entities') or 0)} 家，利益冲突 {len(confs)} 条",
            "结合 Excel 可编辑透明加权打分卡完成现场审厂、打样验收与账期条款敲定",
        ))
    return out


def synthesize_supplier_conclusions(report: Dict[str, Any]) -> Dict[str, Any]:
    """Synthesize top ranked, numbered, confidence-tagged, actionable conclusions from L3+L4 forensics."""
    if not isinstance(report, dict) or _is_blocked_or_empty(report):
        return report
    findings = _extract_findings(report)
    if not findings:
        return report
    return _apply_conclusions(
        report,
        "supplier_forensics",
        findings,
        consolidated_limit_note="所有口径局限与样本边界已统一收口至本附录，结论严格基于已返回客观数据与标注置信度。",
    )
