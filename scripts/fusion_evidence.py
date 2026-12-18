"""Pair site capacity evidence with permits and admission checks."""

from __future__ import annotations

import re


def _count(value):
    text = str(value).replace(",", "").strip()
    return int(text) if text.isdecimal() else None


def _site_capacity(peer):
    capacity = peer.get("factory_capacity_evidence") or {}
    production_lines = _count(capacity.get("production_lines"))
    monthly_output = capacity.get("monthly_output")
    if production_lines and monthly_output:
        return production_lines, monthly_output
    # Earlier snapshots record the supplied metrics together in a display field.
    display = peer.get("factory_channel_display") or ""
    lines = re.search(r"(?:^|｜)\s*产线\s+([0-9]+)\s*(?:｜|$)", display)
    output = re.search(r"(?:^|｜)\s*月产\s+([^｜]+)", display)
    if lines and int(lines[1]) > 0 and output and output[1].strip() not in {"-", "未知", "未披露"}:
        return int(lines[1]), output[1].strip()
    return None


def _peer_review(peers):
    paired = []
    gaps = []
    for peer in peers:
        name = peer.get("name")
        if not name:
            continue
        capacity = _site_capacity(peer)
        active = _count((peer.get("cert_expiry") or {}).get("pollution_active_count"))
        if capacity and active:
            production_lines, monthly_output = capacity
            paired.append(f"{name}披露 {production_lines:,} 条产线、月产 {monthly_output}及 {active} 项在期排污许可")
        else:
            gaps.append(name)
    if paired:
        text = "。".join(paired)
        if gaps:
            text += "。" + "、".join(gaps) + "的产能与许可配对证据待补"
        return text + "。统一以拟供货基地的许可证、有效产线及近三个月产量做现场对照。"
    return "候选供应商的产能或排污许可待核，先补齐同一生产基地的产线、月产量和现行许可，再定标。"


def fusion_findings(data: dict) -> list[str]:
    if data.get("report_type") != "supplier_evaluation_direct":
        return []
    if (data.get("data_source") or {}).get("dry_run"):
        return []
    if (data.get("subject") or {}).get("resolved") is not True:
        return ["先核验供应商工商主体及生产基地归属，再查验现行许可和现场产能。"]

    core = data.get("core_analysis") or {}
    profile = core.get("se_profile") or {}
    certs = data.get("cert_expiry") or core.get("cert_expiry") or {}
    product_count = _count(profile.get("主要产品统计数"))
    pollution_total = _count(certs.get("pollution_total"))
    pollution_active = _count(certs.get("pollution_active_count"))
    expiry = certs.get("pollution_latest_expire")
    product = f"公开工厂资料列出 {product_count:,} 项主要产品。" if product_count is not None else ""
    if pollution_total and pollution_active == 0 and isinstance(expiry, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", expiry):
        permit = f"资料中的排污许可到期日为 {expiry}，需向拟供货基地核验新证。"
    else:
        permit = "准入前需核验拟供货基地适用的排污许可及准许经营范围。"
    lines = [
        product + permit + "经现场核对设备、月产量和订单排产后，再确认可供货量。"
    ]
    peers = core.get("peer_comparison") or []
    if peers:
        lines.append(_peer_review(peers))
    return lines


def repair_fusion_caliber(data: dict) -> None:
    """Withhold comparative scores when capacity evidence is incomplete."""
    if data.get("report_type") != "supplier_evaluation_direct" or (data.get("data_source") or {}).get("dry_run"):
        return
    core = data.get("core_analysis") or {}
    scorecard = core.get("supplier_scorecard") or {}
    peers = core.get("peer_comparison") or scorecard.get("peer_comparison") or []
    missing = [p["name"] for p in peers if p.get("name") and _site_capacity(p) is None]
    if not missing:
        return

    for peer in peers:
        if _site_capacity(peer) is None:
            (peer.get("sub_scores") or {})["factory_capacity"] = None
        peer.update(weighted_score=None, weighted_score_display="待补证据", rank="-", rank_num=None)
        if not peer.get("veto_triggered") and not peer.get("yellow_triggered"):
            peer["recommendation"] = "统一标准并行审厂"
    core["peer_comparison"] = peers
    if scorecard:
        scorecard["peer_comparison"] = peers

    headline = f"{'、'.join(missing)}缺少可配对的产线与月产量资料，候选暂缓评分与排序"
    action = "对拟供货基地核验设备、月产量和现行许可，补齐同口径资料后再定标"
    findings = (core.get("supplier_forensics") or {}).get("synthesized_conclusions") or []
    for finding in findings:
        if finding.get("layer") != "多候选供应商双轨比选与定标建议":
            continue
        old = finding.get("summary_line")
        sentence = f"{headline}。{action}。"
        finding.update(headline=headline, summary_line=sentence, evidence="拟供货基地的产线与月产量资料未齐", action=action, confidence="待现场核验")
        data["executive_summary"] = [sentence if s == old else s for s in data.get("executive_summary") or []]
        for insight in data.get("insights") or []:
            if finding["layer"] in (insight.get("feature") or ""):
                insight.update(evidence=finding["evidence"], interpretation=sentence)
