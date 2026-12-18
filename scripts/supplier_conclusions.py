#!/usr/bin/env python3
"""Executive Conclusion Synthesis Engine for supplier-evaluation-skill (Severity x Confidence ranked, sample-gated)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_SEV_WEIGHT = {
    "P0红线": 100.0,
    "P0阻断": 100.0,
    "核心定标": 92.0,
    "高关注": 86.0,
    "双轨门禁": 84.0,
    "合规核查(控股/管理)": 82.0,
    "合规核查(集团关联)": 74.0,
    "合规核查": 74.0,
    "中关注": 66.0,
    "核心发现": 62.0,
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
    dual = report.get("risk_dual_track") or core.get("risk_dual_track") or {}
    cert = report.get("cert_expiry") or core.get("cert_expiry") or {}
    gate = _pagination_gate(report)
    out: List[Dict[str, Any]] = []

    vetos = [v for v in (sc.get("veto_checks") or []) if isinstance(v, Mapping) and v.get("triggered")]
    if vetos:
        conf, cs = _detail_conf(0, gate, is_stats=True)
        out.append(_mk(
            "P0红线", conf, cs, "须暂停准入的事项",
            f"当前存续及近12个月有 {len(vetos)} 项事项须暂停准入：{'；'.join(str(v.get('item') or v.get('name')) for v in vetos[:3])}",
            "准入核查结果为暂停准入，待采购合规与法务核查。",
            "暂缓准入。采购合规与法务须核验结案情况和履约保障方案，之后方可提交特批",
        ))
    elif dual:
        conf, cs = _detail_conf(0, gate, is_stats=True)
        hard_n = int(dual.get("hard_veto_count") or 0)
        yellow_n = int(dual.get("yellow_light_count") or 0)
        hist_n = int(dual.get("historical_count") or 0)
        cur_obs = int(dual.get("current_observe_count") or 0)
        if yellow_n > 0:
            y_lbls = "；".join(str(x.get("category") or "") for x in (dual.get("yellow_light_items") or [])[:3])
            out.append(_mk(
                "高关注", conf, cs, "附条件考察",
                f"未发现须暂停准入的事项。当前及近12个月有 {yellow_n} 项事项待核验（{y_lbls}）。12个月以前的已结记录共 {hist_n} 类，供参考",
                f"以 {dual.get('cutoff_date', '-')} 为界，须暂停准入 {hard_n} 项、需核验 {yellow_n} 项、更早的已结记录 {hist_n} 类",
                "索取近期事项的整改证明，并设定试用期供货限额",
            ))
        else:
            hist_lbls = "、".join(str(x.get("category") or "") for x in (dual.get("historical_items") or [])[:3]) or "公开记录中未见重大历史风险"
            out.append(_mk(
                "双轨门禁", conf, cs, "建议进入现场审核",
                f"当前存续及近12个月公开记录中，须暂停准入的事项 0 项、需附条件考察的事项 0 项。12个月以前已结记录 {hist_n} 类（{hist_lbls}），供评审参考",
                f"时间切分点：{dual.get('cutoff_date', '-')} ｜ 近期一般涉诉/公告观察 {cur_obs} 类 ｜ 历史已结 {hist_n} 类",
                "安排现场审核和样品检测，核实近12个月未决诉讼是否影响供货",
            ))

    # Certificate Expiry / 断证预警 conclusion
    cert_alerts = list(cert.get("alerts") or []) if isinstance(cert, Mapping) else []
    if cert_alerts:
        conf, cs = _detail_conf(len(cert_alerts), gate, is_l4=True)
        sev = "高关注" if (cert.get("expiring_90d_count") or cert.get("expired_unrenewed_count")) else "中关注"
        out.append(_mk(
            sev, conf, cs, "重要证照到期与续证情况",
            f"资质认证总览 {cert.get('total_certificates', '-')} 项、企业资质 {cert.get('enterprise_qual_total', 0)} 项，其中 {len(cert_alerts)} 项证照即将到期或未见续证记录：{cert.get('warning_headline', '-')}",
            f"90日内临期 {cert.get('expiring_90d_count', 0)} 项 ｜ 已过期未见续证 {cert.get('expired_unrenewed_count', 0)} 项（评估基准日 {cert.get('ref_date', '-')}）",
            str(cert_alerts[0].get("action") or "签约前核验最新高企复审公示/续证回执及实际生产基地排污许可原件"),
        ))

    confs = list(f.get("conflict_and_collusion") or [])
    buyer_checked = str(f.get("buyer_checked") or (report.get("subject") or {}).get("buyer_company") or "").strip()
    if confs:
        conf, cs = _detail_conf(len(confs), gate, is_l4=True)
        out.append(_mk(
            "高关注", conf, cs, "采购方利益冲突与陪标排查",
            f"检出 {len(confs)} 项隐性关联/利益冲突线索（首项：{confs[0].get('target_entity') or confs[0].get('entity_a')}）",
            f"证据链：{confs[0].get('evidence_chain') or confs[0].get('evidence') or confs[0].get('chain') or '-'}",
            "立即移交内审廉洁合规部门核查采购回避与同行陪标嫌疑",
        ))
    elif buyer_checked:
        conf, cs = _detail_conf(1, gate, is_l4=True)
        out.append(_mk(
            "核心发现", conf, cs, "采购方利益冲突核验通过",
            f"已比对采购方「{buyer_checked}」与候选供应商 1–4 级股权、实控人及董监高，剔除港股通/公募基金托管账户后未检出利益冲突",
            f"累计核查关联实体 {int((f.get('summary_kpis') or {}).get('probed_entities') or 0)} 家，利益冲突命中 0 项",
            "利益冲突初审通过，可按标准采购回避声明流程进入商务评审",
        ))

    peers = list(sc.get("peer_comparison") or core.get("peer_comparison") or [])
    if len(peers) >= 2:
        conf, cs = _detail_conf(len(peers), gate, is_stats=True)
        top_p = peers[0]
        second_p = peers[1]
        veto_n = sum(1 for p in peers if p.get("veto_triggered"))
        yellow_p = sum(1 for p in peers if p.get("yellow_triggered"))
        cert_warn_n = sum(1 for p in peers if (p.get("expiring_90d_count") or p.get("expired_unrenewed_count")))
        out.append(_mk(
            "核心定标", conf, cs, "多候选供应商双轨比选与定标建议",
            f"按统一规则对 {len(peers)} 家候选进行六项加权评分及准入核查：首选「{top_p.get('name')}」（{top_p.get('weighted_score')} 分 · {top_p.get('recommendation')}），二供备选「{second_p.get('name')}」（{second_p.get('weighted_score')} 分 · {second_p.get('recommendation')}）；须暂停准入 {veto_n} 家、附条件考察 {yellow_p} 家、证照即将到期或未见续证 {cert_warn_n} 家",
            f"分别核查当前及近12个月风险和更早的已结记录，并对比资质数量、证照有效期、工厂产线及权威榜单",
            "依据多候选横向比选总表优先安排前两名并行驻厂审核并核验临期续证进度，构建「主供+二供」韧性供应格局",
        ))

    stress = list(f.get("stress_checks") or [])
    for st in stress[:2]:
        dim_txt = str(st.get("dimension") or "")
        if cert_alerts and ("效期" in dim_txt or "断证" in dim_txt or "续证" in dim_txt):
            continue
        conf, cs = _detail_conf(0, gate, is_stats=True)
        out.append(_mk(
            str(st.get("severity") or "中关注"), conf, cs, dim_txt or "履约压力核验",
            f"{st.get('dimension', '履约核验')}：{st.get('signal_b') or st.get('finding') or '-'}",
            f"对照：{st.get('signal_a', '-')}",
            str(st.get("audit_action") or st.get("action") or "在 Excel 透明加权打分卡中补充现场审厂分并核验账期承受能力"),
        ))

    subs = [s for s in (f.get("subsidiary_contagion") or []) if isinstance(s, Mapping) and s.get("has_contagion")]
    if subs:
        conf, cs = _detail_conf(len(subs), gate, is_l4=True)
        out.append(_mk(
            "高关注", conf, cs, "供应商关联子公司风险传导",
            f"核查 {len(f.get('subsidiary_contagion') or [])} 家子公司，发现 {len(subs)} 家有相关司法记录（首家：{subs[0].get('name')}）",
            f"暴露信号：{subs[0].get('risk_flags', '-')}",
            "确认实际签约及生产交付主体与涉诉子公司法律隔离，并在合同中增设连带违约保护条款",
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
            "核心发现", conf, cs, "资质体系与历史中标履约背书",
            f"认证总览 {qs.get('cert_total', '-')} 项、高企认证 {qs.get('hitech_count', 0)} 条（有效 {qs.get('hitech_active_count', 0)} 项）、企业资质 {qs.get('enterprise_qual_total', 0)} 项、近样本招投标 {bs.get('bid_count', 0)} 条，代表下游客户涵盖：{cust_disp}",
            f"核查关联主体 {int((f.get('summary_kpis') or {}).get('probed_entities') or 0)} 家，利益冲突 {len(confs)} 条",
            "结合 6 维加权评估框架完成现场审厂、打样验收与账期条款敲定",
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
