#!/usr/bin/env python3
"""L3 Fulfillment Stress Test + L4 Buyer-Conflict, Peer-Collusion, Qualification & Subsidiary Contagion for supplier-evaluation-skill."""
from __future__ import annotations

import asyncio
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from multi_mcp_client import MultiMcpClient


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    return " ".join(str(v).split()) or default


def _i(v: Any) -> Optional[int]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    m = re.search(r"-?\d+", str(v).replace(",", ""))
    return int(m.group()) if m else None


def _as_res(raw: Any) -> Any:
    if isinstance(raw, dict) and isinstance(raw.get("result"), (dict, list)):
        return raw["result"]
    return raw


def _first_list(raw: Any) -> List[Dict[str, Any]]:
    obj = _as_res(raw)
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    if isinstance(obj, dict):
        for k in ("resultList", "items", "list", "rows", "records", "data"):
            v = obj.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


def _norm_addr(addr: str) -> str:
    return re.sub(r"[\s,，;；\-—()（）]+", "", addr or "").strip()


def _extract_profile(name: str, base_res: Any, g4_res: Any, person_res: Any) -> Dict[str, Any]:
    b = _as_res(base_res) if isinstance(base_res, dict) and "_error" not in base_res else {}
    info = b.get("base_info") if isinstance(b, dict) and isinstance(b.get("base_info"), dict) else (b if isinstance(b, dict) else {})
    g4 = _as_res(g4_res) if isinstance(g4_res, dict) and "_error" not in g4_res else {}
    holders: Dict[str, int] = {}
    controllers: set[str] = set()
    for h in (g4.get("calHolderList") or []) if isinstance(g4, dict) else []:
        if isinstance(h, dict):
            hn = _s(h.get("name"), "")
            if hn and hn != "-":
                lvl = _i(h.get("level")) or 1
                holders[hn] = min(holders.get(hn, lvl), lvl)
                if h.get("isController") in (1, "1", True, "true"):
                    controllers.add(hn)
    execs: set[str] = set()
    for p in _first_list(person_res):
        pn = _s(p.get("name"), "")
        if pn and pn != "-":
            execs.add(pn)
    lrep = _s(info.get("legalRepresentative") or info.get("legalPersonName"), "")
    if lrep and lrep != "-":
        execs.add(lrep)
    addr = _s(info.get("address") or info.get("regAddr") or info.get("regAddress"), "")
    phone = _s(info.get("phoneNumber") or info.get("contactPhone") or info.get("phone"), "")
    return {
        "name": name,
        "holders": holders,
        "controllers": controllers,
        "execs": execs,
        "address": addr,
        "phone": phone,
    }


def _compare_profiles(a: Mapping[str, Any], b: Mapping[str, Any], relation_role: str) -> Optional[Dict[str, str]]:
    if a["name"] == b["name"]:
        return None
    reasons: List[str] = []
    if a["name"] in b["holders"] or b["name"] in a["holders"]:
        reasons.append("直接/多级交叉持股关系")
    shared_ctrl = sorted((set(a["controllers"]) & set(b["controllers"])) - {""})
    if shared_ctrl:
        reasons.append(f"共同实控人({ '、'.join(shared_ctrl[:2]) })")
    shared_h = sorted((set(a["holders"]) & set(b["holders"])) - {""})
    if shared_h:
        top_h = shared_h[0]
        reasons.append(f"共同1–4级股东({top_h}，穿透第{a['holders'][top_h]}/{b['holders'][top_h]}层)")
    shared_e = sorted((set(a["execs"]) & set(b["execs"])) - {""})
    if shared_e:
        reasons.append(f"董监高/法定代表人交叉({ '、'.join(shared_e[:2]) })")
    if a["address"] and b["address"] and _norm_addr(a["address"]) == _norm_addr(b["address"]):
        reasons.append("注册地址完全一致")
    if a["phone"] and b["phone"] and a["phone"] == b["phone"]:
        reasons.append("工商联系电话一致")
    if not reasons:
        return None
    sev = "高关注" if ("交叉持股" in reasons[0] or shared_ctrl or shared_h or len(reasons) >= 2) else "中关注"
    return {
        "target_entity": str(b["name"]),
        "relation_role": relation_role,
        "conflict_type": "采购方利益冲突排查" if "采购方" in relation_role else "陪标/同业供应商关联核查",
        "severity": sev,
        "evidence_chain": "；".join(reasons),
        "action": "提请采购内控与审计部门核查关联方利益回避或围串标合规性",
    }


def _fmt_capital(val: Any) -> str:
    if val in (None, "", "-", "—"):
        return "-"
    if isinstance(val, Mapping):
        raw_v = val.get("value")
        coin = str(val.get("coinType") or val.get("currency") or "").strip()
        unit = str(val.get("unit") or "").strip()
        if raw_v in (None, ""):
            return "-"
        try:
            fv = float(str(raw_v).replace(",", ""))
            if unit:
                num_txt = f"{int(fv):,}" if fv.is_integer() else f"{fv:,.2f}".rstrip("0").rstrip(".")
                return f"{coin} {num_txt}{unit}".strip()
            if fv >= 1e8:
                return f"{coin} {fv / 1e8:.2f}亿".strip()
            if fv >= 1e4:
                return f"{coin} {fv / 1e4:.0f}万".strip()
            return f"{coin} {fv:.0f}".strip()
        except (TypeError, ValueError):
            return f"{coin} {raw_v}{unit}".strip()
    return _s(val)


def _extract_peer_benchmark_raw(
    peer_name: str,
    *,
    base_res: Any,
    lit_res: Any,
    xg_res: Any,
    pen_res: Any,
    anom_res: Any,
    mort_res: Any,
    qual_prof_res: Any,
    qual_ht_res: Any,
    fac_prof_res: Any,
    fac_cap_res: Any,
    fac_prod_res: Any,
    ch_ana_res: Any,
    ch_cust_res: Any,
    bid_res: Any,
) -> Dict[str, Any]:
    """Normalize multi-domain MCP responses for a peer supplier into the shared benchmark input schema."""
    b = _as_res(base_res) if isinstance(base_res, dict) and "_error" not in base_res else {}
    info = b.get("base_info") if isinstance(b, dict) and isinstance(b.get("base_info"), dict) else (b if isinstance(b, dict) else {})
    canon_name = _s(info.get("name") or info.get("entName") or peer_name, peer_name)
    op_status = _s(info.get("operStatus") or info.get("regStatus") or info.get("enterpriseStatus"), "-")
    reg_cap = _fmt_capital(info.get("regCapital") or info.get("registeredCapital") or info.get("regCap"))
    est_date = _s(info.get("establishDate") or info.get("estiblishTime") or info.get("foundTime"), "-")[:10]

    lt = _as_res(lit_res) if isinstance(lit_res, dict) and "_error" not in lit_res else {}
    lp = lt.get("profile") if isinstance(lt, dict) and isinstance(lt.get("profile"), dict) else (lt if isinstance(lt, dict) else {})
    hearings = _i(lp.get("caKaitingTotal") or lp.get("courtCount")) or 0
    judgments = _i(lp.get("jdTotal") or lp.get("judgmentCount")) or 0
    enforcement = _i(lp.get("enforcementTotal") or lp.get("executedCount")) or 0
    dishonest = _i(lp.get("edTotal") or lp.get("dishonestCount")) or 0
    restrictions = _i(lp.get("limitedTotal") or lp.get("limitHighCount")) or len(_first_list(xg_res))

    def _cnt_or_len(res_obj: Any) -> int:
        o = _as_res(res_obj) if isinstance(res_obj, dict) and "_error" not in res_obj else {}
        if isinstance(o, dict) and o.get("total") is not None:
            iv = _i(o.get("total"))
            if iv is not None:
                return iv
        return len(_first_list(res_obj))

    penalties = _cnt_or_len(pen_res)
    anomalies = _cnt_or_len(anom_res)
    mortgages = _cnt_or_len(mort_res)

    qp = _as_res(qual_prof_res) if isinstance(qual_prof_res, dict) and "_error" not in qual_prof_res else {}
    cert_total = _i(qp.get("total") or qp.get("certCount") or qp.get("qualCount")) if isinstance(qp, dict) else None
    ht_rows = _first_list(qual_ht_res)

    fp = _as_res(fac_prof_res) if isinstance(fac_prof_res, dict) and "_error" not in fac_prof_res else {}
    fc = _as_res(fac_cap_res) if isinstance(fac_cap_res, dict) and "_error" not in fac_cap_res else {}
    fprod = _as_res(fac_prod_res) if isinstance(fac_prod_res, dict) and "_error" not in fac_prod_res else {}
    fp_d = fp if isinstance(fp, dict) else {}
    fc_d = fc if isinstance(fc, dict) else {}
    fprod_d = fprod if isinstance(fprod, dict) else {}
    factory_lines = _s(fc_d.get("productionLineCount") or fc_d.get("lineCount") or fp_d.get("productionLineCount"), "-")
    factory_products = _i(fprod_d.get("productCount") or fprod_d.get("mainProductCount") or fprod_d.get("total")) or len(_first_list(fac_prod_res))
    factory_workers = _s(fp_d.get("factoryScale") or fc_d.get("workerCount") or fp_d.get("staffSize"), "-")
    factory_equip = _s(fc_d.get("mainEquipment") or fc_d.get("equipment"), "-")
    iso_cert = _s(fc_d.get("managementCertification") or fp_d.get("certification") or fc_d.get("qualityCert"), "-")

    ch_a = _as_res(ch_ana_res) if isinstance(ch_ana_res, dict) and "_error" not in ch_ana_res else {}
    ch_nodes = 0
    if isinstance(ch_a, dict):
        for k in ("channelCount", "total", "customerCount", "supplierCount", "dealerCount"):
            iv = _i(ch_a.get(k))
            if iv:
                ch_nodes = max(ch_nodes, iv)
    cust_rows = _first_list(ch_cust_res)
    bid_rows = _first_list(bid_res)
    dedup_bids = list({(x.get("biddingId") or x.get("title") or idx): x for idx, x in enumerate(bid_rows)}.values())

    return {
        "name": canon_name,
        "is_primary": False,
        "dry_run": False,
        "operating_status": op_status,
        "registered_capital": reg_cap,
        "establish_date": est_date,
        "hitech_count": len(ht_rows),
        "cert_total": cert_total,
        "iso_cert": iso_cert,
        "hearings_count": hearings,
        "judgments_count": judgments,
        "enforcement_count": enforcement,
        "dishonest_count": dishonest,
        "restriction_count": restrictions,
        "penalties_count": penalties,
        "anomalies_count": anomalies,
        "serious_violation_count": 0,
        "bankruptcy_count": 0,
        "tax_arrear_count": 0,
        "mortgages_count": mortgages,
        "factory_lines": factory_lines,
        "factory_products": factory_products,
        "factory_workers": factory_workers,
        "factory_equipment": factory_equip,
        "channel_nodes": ch_nodes,
        "customers_count": len(cust_rows),
        "bidding_count": len(dedup_bids),
        "recruitment_jobs": 0,
    }


_FULL_NAME_HINTS = ("公司", "集团", "有限", "院", "厂", "中心", "事务所", "合作社", "合伙")


async def _resolve_peer_names(client: MultiMcpClient, peer_suppliers: Sequence[str], primary_name: str) -> List[str]:
    clean_peers: List[str] = []
    seen: set[str] = {primary_name}
    to_resolve: List[tuple[int, str]] = []
    raw_list: List[str] = []
    for p in peer_suppliers:
        ps = str(p or "").strip()
        if not ps or ps in seen:
            continue
        seen.add(ps)
        raw_list.append(ps)
        if not any(h in ps for h in _FULL_NAME_HINTS):
            to_resolve.append((len(raw_list) - 1, ps))
    if to_resolve:
        calls = [
            (f"res_{idx}", "enterprise", "enterprise_get_keyword_search", {"matchKeyword": kw, "pageSize": 3})
            for idx, kw in to_resolve
        ]
        res_map = await client.call_many(calls)
        for idx, kw in to_resolve:
            rows = _first_list(res_map.get(f"res_{idx}"))
            if rows:
                cand = _s(rows[0].get("name") or rows[0].get("entName"), kw)
                if cand and cand != "-" and cand != primary_name:
                    raw_list[idx] = cand
    for nm in raw_list:
        if nm and nm not in clean_peers and nm != primary_name:
            clean_peers.append(nm)
    return clean_peers[:8]


async def _collect_peer_benchmarks_with_client(
    client: MultiMcpClient,
    peer_names: Sequence[str],
    existing_base_map: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    if not peer_names:
        return []
    existing_base_map = existing_base_map or {}
    await client.warmup(["enterprise", "risk", "qualification", "factory", "channel", "bidding"])
    calls: list[tuple[str, str, str, Dict[str, Any]]] = []
    for idx, pname in enumerate(peer_names):
        mk = {"matchKeyword": pname, "keywordType": "name"}
        if pname not in existing_base_map:
            calls.append((f"pb_base_{idx}", "enterprise", "enterprise_get_enterprise_base_info", {"keyword": pname}))
        calls.extend([
            (f"pb_lit_{idx}", "risk", "risk_insight_litigation_risk_profile", mk),
            (f"pb_xg_{idx}", "risk", "risk_insight_consumption_restrictions", {**mk, "pageIndex": 1, "pageSize": 5}),
            (f"pb_pen_{idx}", "risk", "risk_insight_penalties", mk),
            (f"pb_anom_{idx}", "risk", "risk_insight_business_anomalies", mk),
            (f"pb_mort_{idx}", "risk", "risk_insight_chattel_mortgage", mk),
            (f"pb_qp_{idx}", "qualification", "qualification_bigdata_qualification_certificate_profile", mk),
            (f"pb_qht_{idx}", "qualification", "qualification_bigdata_hitech_enterprise_cert", {**mk, "pageIndex": 1, "pageSize": 10}),
            (f"pb_fp_{idx}", "factory", "factory_insight_factory_profile", mk),
            (f"pb_fc_{idx}", "factory", "factory_insight_factory_capabilities", mk),
            (f"pb_fprod_{idx}", "factory", "factory_insight_factory_product_stats", mk),
            (f"pb_cha_{idx}", "channel", "channel_insight_channel_analysis", mk),
            (f"pb_chc_{idx}", "channel", "channel_insight_enterprise_customers", {**mk, "pageIndex": 1, "pageSize": 10}),
            (f"pb_bid_{idx}", "bidding", "bid_bigdata_bidding_info", {**mk, "pageIndex": 1, "pageSize": 10}),
        ])
    pb_res = await client.call_many(calls) if calls else {}
    out: List[Dict[str, Any]] = []
    for idx, pname in enumerate(peer_names):
        base_r = existing_base_map.get(pname) if pname in existing_base_map else pb_res.get(f"pb_base_{idx}")
        out.append(
            _extract_peer_benchmark_raw(
                pname,
                base_res=base_r,
                lit_res=pb_res.get(f"pb_lit_{idx}"),
                xg_res=pb_res.get(f"pb_xg_{idx}"),
                pen_res=pb_res.get(f"pb_pen_{idx}"),
                anom_res=pb_res.get(f"pb_anom_{idx}"),
                mort_res=pb_res.get(f"pb_mort_{idx}"),
                qual_prof_res=pb_res.get(f"pb_qp_{idx}"),
                qual_ht_res=pb_res.get(f"pb_qht_{idx}"),
                fac_prof_res=pb_res.get(f"pb_fp_{idx}"),
                fac_cap_res=pb_res.get(f"pb_fc_{idx}"),
                fac_prod_res=pb_res.get(f"pb_fprod_{idx}"),
                ch_ana_res=pb_res.get(f"pb_cha_{idx}"),
                ch_cust_res=pb_res.get(f"pb_chc_{idx}"),
                bid_res=pb_res.get(f"pb_bid_{idx}"),
            )
        )
    return out


async def _probe_peer_benchmarks_only_async(enterprise: str, peer_suppliers: Sequence[str]) -> List[Dict[str, Any]]:
    async with MultiMcpClient() as client:
        await client.warmup(["enterprise", "risk", "qualification", "factory", "channel", "bidding"])
        resolved_peers = await _resolve_peer_names(client, peer_suppliers, enterprise)
        return await _collect_peer_benchmarks_with_client(client, resolved_peers)


def probe_peer_benchmarks(enterprise: str, peer_suppliers: Sequence[str]) -> List[Dict[str, Any]]:
    """Collect comparable public metrics for peer suppliers even when deep conflict probe is disabled."""
    if not peer_suppliers:
        return []
    try:
        return asyncio.run(_probe_peer_benchmarks_only_async(enterprise, peer_suppliers))
    except Exception:
        return []


async def _probe_supplier_async(
    enterprise: str,
    buyer_company: str = "",
    peer_suppliers: Sequence[str] = (),
    investments: Sequence[Mapping[str, Any]] = (),
    *,
    max_entities: int = 10,
) -> Dict[str, Any]:
    errors: List[str] = []
    sub_targets: List[Dict[str, str]] = []
    seen_s: set[str] = {enterprise}
    for inv in investments:
        if len(sub_targets) >= min(max_entities, 6):
            break
        if not isinstance(inv, Mapping):
            continue
        nm = _s(inv.get("被投资企业") or inv.get("企业名称") or inv.get("name") or inv.get("investEnterprise"), "")
        if not nm or nm == "-" or nm in seen_s or "其他" in nm:
            continue
        seen_s.add(nm)
        sub_targets.append({
            "name": nm,
            "ratio": _s(inv.get("持股比例") or inv.get("投资比例") or inv.get("ratio")),
            "status": _s(inv.get("经营状态") or inv.get("operStatus")),
        })

    async with MultiMcpClient() as client:
        warmup_domains = ["enterprise", "risk", "bidding", "qualification", "channel"]
        if peer_suppliers:
            warmup_domains.append("factory")
        await client.warmup(warmup_domains)

        resolved_peers = await _resolve_peer_names(client, peer_suppliers, enterprise) if peer_suppliers else []
        compare_targets: List[tuple[str, str]] = []
        seen_c: set[str] = {enterprise}
        if buyer_company and buyer_company.strip() and buyer_company.strip() not in seen_c:
            bc = buyer_company.strip()
            seen_c.add(bc)
            compare_targets.append((bc, "招标/采购甲方"))
        for ps in resolved_peers:
            if ps and ps not in seen_c and len(compare_targets) < min(max_entities, 8):
                seen_c.add(ps)
                compare_targets.append((ps, "指定竞标/同行供应商"))

        calls: list[tuple[str, str, str, Dict[str, Any]]] = [
            ("s_base", "enterprise", "enterprise_get_enterprise_base_info", {"keyword": enterprise}),
            ("s_g4", "enterprise", "enterprise_get_four_level_graph", {"matchKeyword": enterprise, "keywordType": "name"}),
            ("s_person", "enterprise", "enterprise_get_enterprise_main_person_info", {"keyword": enterprise}),
            ("s_bid", "bidding", "bid_bigdata_bidding_info", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 20}),
            ("s_qual_prof", "qualification", "qualification_bigdata_qualification_certificate_profile", {"matchKeyword": enterprise, "keywordType": "name"}),
            ("s_qual_ht", "qualification", "qualification_bigdata_hitech_enterprise_cert", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 10}),
            ("s_cust", "channel", "channel_insight_enterprise_customers", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 10}),
        ]
        for idx, sub in enumerate(sub_targets):
            snm = sub["name"]
            calls.extend([
                (f"sub_sc_{idx}", "risk", "enterprise_risk_insight_score", {"matchKeyword": snm, "keywordType": "name"}),
                (f"sub_lt_{idx}", "risk", "risk_insight_litigation_risk_profile", {"matchKeyword": snm, "keywordType": "name"}),
                (f"sub_xg_{idx}", "risk", "risk_insight_consumption_restrictions", {"matchKeyword": snm, "keywordType": "name", "pageIndex": 1, "pageSize": 5}),
            ])
        res = await client.call_many(calls)

        sup_prof = _extract_profile(enterprise, res.get("s_base"), res.get("s_g4"), res.get("s_person"))

        # Discover extra co-bidders from recent bidding records if peer_suppliers not maxed out
        bid_rows = _first_list(res.get("s_bid"))
        bid_buyers: Dict[str, int] = {}
        for b_item in bid_rows:
            for pb in (b_item.get("purchasingBidderList") or b_item.get("biddingPurchasingInfoList") or []):
                bn = _s(pb.get("name") if isinstance(pb, dict) else pb, "")
                if bn and bn != "-" and bn != enterprise:
                    bid_buyers[bn] = bid_buyers.get(bn, 0) + 1
                    if not buyer_company and bn not in seen_c and len(compare_targets) < min(max_entities, 6):
                        seen_c.add(bn)
                        compare_targets.append((bn, "历史中标/合作甲方"))

        # Probe compare targets (buyer + peers + top buyers from bidding)
        cmp_calls: list[tuple[str, str, str, Dict[str, Any]]] = []
        for idx, (cname, _) in enumerate(compare_targets):
            cmp_calls.extend([
                (f"cmp_b_{idx}", "enterprise", "enterprise_get_enterprise_base_info", {"keyword": cname}),
                (f"cmp_g4_{idx}", "enterprise", "enterprise_get_four_level_graph", {"matchKeyword": cname, "keywordType": "name"}),
                (f"cmp_p_{idx}", "enterprise", "enterprise_get_enterprise_main_person_info", {"keyword": cname}),
            ])
        cmp_res = await client.call_many(cmp_calls) if cmp_calls else {}

        conflict_links: List[Dict[str, str]] = []
        base_by_name: Dict[str, Any] = {}
        for idx, (cname, crole) in enumerate(compare_targets):
            base_by_name[cname] = cmp_res.get(f"cmp_b_{idx}")
            c_prof = _extract_profile(cname, cmp_res.get(f"cmp_b_{idx}"), cmp_res.get(f"cmp_g4_{idx}"), cmp_res.get(f"cmp_p_{idx}"))
            hit = _compare_profiles(sup_prof, c_prof, crole)
            if hit:
                conflict_links.append(hit)

        peer_benchmarks: List[Dict[str, Any]] = []
        if resolved_peers:
            peer_benchmarks = await _collect_peer_benchmarks_with_client(client, resolved_peers, existing_base_map=base_by_name)

        sub_contagion: List[Dict[str, Any]] = []
        for idx, sub in enumerate(sub_targets):
            sc = _as_res(res.get(f"sub_sc_{idx}")) if isinstance(res.get(f"sub_sc_{idx}"), dict) and "_error" not in res[f"sub_sc_{idx}"] else {}
            lt = _as_res(res.get(f"sub_lt_{idx}")) if isinstance(res.get(f"sub_lt_{idx}"), dict) and "_error" not in res[f"sub_lt_{idx}"] else {}
            lp = lt.get("profile") if isinstance(lt, dict) and isinstance(lt.get("profile"), dict) else (lt if isinstance(lt, dict) else {})
            sx = _i(lp.get("edTotal") or lp.get("dishonestCount")) or 0
            xg = _i(lp.get("limitedTotal") or lp.get("limitHighCount")) or len(_first_list(res.get(f"sub_xg_{idx}")))
            ex = _i(lp.get("enforcementTotal") or lp.get("executedCount")) or 0
            kt = _i(lp.get("caKaitingTotal") or lp.get("courtCount")) or 0
            flags = [lbl for cnt, lbl in ((sx, f"失信({sx})"), (xg, f"限高({xg})"), (ex, f"被执行({ex})"), (kt, f"开庭({kt})")) if cnt > 0]
            has_risk = bool(sx > 0 or xg > 0 or ex > 0 or kt >= 5)
            sub_contagion.append({
                "name": sub["name"],
                "ratio": sub["ratio"],
                "status": sub["status"],
                "risk_score": _s(sc.get("score")) if isinstance(sc, dict) else "-",
                "risk_flags": "、".join(flags) or "暂无司法红线命中",
                "severity": "高关注" if (sx > 0 or xg > 0) else ("中关注" if has_risk else "提示参考"),
                "has_contagion": has_risk,
            })

        qp = _as_res(res.get("s_qual_prof")) if isinstance(res.get("s_qual_prof"), dict) and "_error" not in res["s_qual_prof"] else {}
        ht_rows = _first_list(res.get("s_qual_ht"))
        cust_rows = _first_list(res.get("s_cust"))
        dedup_bids = list({(b.get("biddingId") or b.get("title") or idx): b for idx, b in enumerate(bid_rows)}.values())
        cust_names = list(dict.fromkeys(
            nm for x in cust_rows
            for nm in [_s(x.get("customName") or x.get("customerName") or x.get("name") or x.get("entName"), "")]
            if nm and nm != "-"
        ))

        qual_summary = {
            "hitech_count": len(ht_rows),
            "hitech_latest": _s(ht_rows[0].get("certificateNo") or ht_rows[0].get("certYear") or ht_rows[0].get("year")) if ht_rows else "-",
            "cert_total": _s(qp.get("total") or qp.get("certCount") or qp.get("qualCount")) if isinstance(qp, dict) else "-",
            "top_customers": "、".join(cust_names[:5]) or "-",
        }
        bidding_summary = {
            "bid_count": len(dedup_bids),
            "top_buyers": "、".join(f"{k}({v}次)" for k, v in sorted(bid_buyers.items(), key=lambda x: -x[1])[:5]) or "-",
        }

    return {
        "probed_entities": len(compare_targets) + len(sub_targets),
        "conflict_and_collusion": conflict_links,
        "subsidiary_contagion": sub_contagion,
        "qual_summary": qual_summary,
        "bidding_summary": bidding_summary,
        "peer_benchmarks": peer_benchmarks,
        "errors": errors,
    }


def probe_supplier_deep(
    enterprise: str,
    buyer_company: str = "",
    peer_suppliers: Sequence[str] = (),
    investments: Sequence[Mapping[str, Any]] = (),
    *,
    max_entities: int = 10,
) -> Dict[str, Any]:
    if not enterprise or enterprise == "-":
        return {"probed_entities": 0, "conflict_and_collusion": [], "subsidiary_contagion": [], "qual_summary": {}, "bidding_summary": {}, "errors": []}
    try:
        return asyncio.run(
            _probe_supplier_async(
                enterprise,
                buyer_company=buyer_company,
                peer_suppliers=peer_suppliers,
                investments=investments,
                max_entities=max_entities,
            )
        )
    except Exception as exc:
        return {"probed_entities": 0, "conflict_and_collusion": [], "subsidiary_contagion": [], "qual_summary": {}, "bidding_summary": {}, "errors": [f"供应商关联穿透异常: {exc}"]}


def _dry_run_supplier_forensics(enterprise: str, buyer_company: str = "") -> Dict[str, Any]:
    buyer_lbl = buyer_company or "示例核心采购方股份有限公司"
    return {
        "dry_run": True,
        "summary_kpis": {
            "stress_alerts": 2,
            "conflict_links": 1,
            "probed_entities": 3,
            "contagion_alerts": 1,
            "bid_records": 5,
            "hitech_certs": 1,
        },
        "stress_checks": [
            {
                "dimension": "履约连续性与红线压力",
                "signal_a": "平台线索显示具名产线与在招岗位活跃",
                "signal_b": "同时存在司法开庭或动产设备抵押记录",
                "severity": "中关注",
                "audit_action": "驻厂核验主要生产设备未被查封或质押处分，并抽盘近 3 个月水电产出单",
            },
            {
                "dimension": "客户集中度与账期回款传导",
                "signal_a": "渠道标签显示固定账期模式",
                "signal_b": "下游客户如出现失信或回款拖欠将挤压供货现金流",
                "severity": "提示参考",
                "audit_action": "核查前五大客户营收占比及应收账款逾期率，防止断供风险",
            },
        ],
        "conflict_and_collusion": [
            {
                "target_entity": buyer_lbl,
                "relation_role": "采购方利益关联排查（样例）",
                "conflict_type": "采购方利益冲突排查",
                "severity": "中关注",
                "evidence_chain": f"【样例演练】{enterprise} 与 {buyer_lbl} 存在历史关联实体交叉任职线索，供内控核验利益回避",
                "action": "提请采购内控与审计部门核查关联方利益回避或围串标合规性",
            }
        ],
        "subsidiary_contagion": [
            {
                "name": f"{enterprise[:6]}精密加工子公司（样例）",
                "ratio": "100%",
                "status": "存续",
                "risk_score": "70",
                "risk_flags": "开庭(2)",
                "severity": "中关注",
                "has_contagion": True,
            }
        ],
        "qual_summary": {
            "hitech_count": 1,
            "hitech_latest": "GR20244400SAMPLE",
            "cert_total": "4",
            "top_customers": "示例整车制造厂、示例智能装备公司",
        },
        "bidding_summary": {
            "bid_count": 5,
            "top_buyers": f"{buyer_lbl}(3次)、示例集团采购中心(2次)",
        },
        "probe_errors": [],
        "methodology": "【样例演练】结合履约承压信号交叉核验与采购方利益冲突/同行疑似陪标穿透、资质与中标历史核查；保留采购委员会人工打分权。",
    }


def build_supplier_forensics(
    model: Mapping[str, Any],
    *,
    report: Optional[Mapping[str, Any]] = None,
    probe_result: Optional[Mapping[str, Any]] = None,
    buyer_company: str = "",
    dry_run: bool = False,
) -> Dict[str, Any]:
    subject_name = _s(model.get("subject_name"), "候选供应商")
    if dry_run:
        return _dry_run_supplier_forensics(subject_name, buyer_company=buyer_company)

    profile = model.get("profile") or {}
    factory = model.get("factory_clues") or {}
    channel = model.get("channel_facts") or {}
    risk_map = {str(r.get("风险维度")): _i(r.get("记录数")) or 0 for r in (model.get("risk_rows") or []) if isinstance(r, Mapping)}
    veto_hits = [v for v in (model.get("veto_checks") or []) if isinstance(v, Mapping) and v.get("triggered")]

    # L3 Fulfillment Stress Test
    stress_checks: List[Dict[str, str]] = []
    if veto_hits:
        stress_checks.append({
            "dimension": "红线门禁与供货履约中断风险",
            "signal_a": f"基础产能线索：{factory.get('产线数', '-')}",
            "signal_b": f"触发 {len(veto_hits)} 项合规红线（{ '、'.join(str(v.get('item')) for v in veto_hits[:3]) }）",
            "severity": "高关注",
            "audit_action": "一票重点核验账户是否被查封/冻结，核查失信限高是否影响签订与开票履约",
        })
    mort_cnt = risk_map.get("动产抵押", 0)
    anom_cnt = risk_map.get("经营异常", 0)
    kt_cnt = risk_map.get("开庭公告", 0)
    if mort_cnt > 0 or kt_cnt > 0:
        stress_checks.append({
            "dimension": "设备受限与未决诉讼对排产产能的挤压",
            "signal_a": f"工厂平台产线/普工：{factory.get('产线数', '-')} / {factory.get('普工人数', '-')}",
            "signal_b": f"动产抵押 {mort_cnt} 笔 / 开庭公告 {kt_cnt} 条 / 经营异常 {anom_cnt} 条",
            "severity": "中关注" if mort_cnt > 0 else "提示参考",
            "audit_action": "现场审厂核对抵押设备清单是否涵盖本次供货关键机台，确认无涉诉停产风险",
        })
    if any(k in _s(channel) for k in ("账期", "授信", "现款")) or anom_cnt > 0:
        stress_checks.append({
            "dimension": "渠道账期结构与经营合规连续性",
            "signal_a": f"渠道特征：{ '、'.join(f'{k}={v}' for k, v in list(channel.items())[:3]) or '-' }",
            "signal_b": f"经营异常 {anom_cnt} 条 / 行政处罚 {risk_map.get('行政处罚', 0)} 条",
            "severity": "提示参考",
            "audit_action": "查验近 12 个月增值税纳税申报表及水电费用凭证验证真实开工率",
        })

    probe_result = probe_result or {}
    conflicts = list(probe_result.get("conflict_and_collusion") or [])
    sub_contagion = list(probe_result.get("subsidiary_contagion") or [])
    qual_summary = dict(probe_result.get("qual_summary") or {})
    bid_summary = dict(probe_result.get("bidding_summary") or {})

    return {
        "dry_run": False,
        "summary_kpis": {
            "stress_alerts": len(stress_checks),
            "conflict_links": len(conflicts),
            "probed_entities": int(probe_result.get("probed_entities") or 0),
            "contagion_alerts": sum(1 for s in sub_contagion if s.get("has_contagion")),
            "bid_records": int(bid_summary.get("bid_count") or 0),
            "hitech_certs": int(qual_summary.get("hitech_count") or 0),
        },
        "stress_checks": stress_checks,
        "conflict_and_collusion": conflicts,
        "subsidiary_contagion": sub_contagion,
        "qual_summary": qual_summary,
        "bidding_summary": bid_summary,
        "probe_errors": list(probe_result.get("errors") or []),
        "methodology": "结合履约压力交叉检查与采购方利益关联/同行疑似陪标穿透、资质证书及招投标履历核查；不生成系统替代表决分，评审打分权完全保留予采购委员会。",
    }
