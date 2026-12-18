#!/usr/bin/env python3
"""L3 Fulfillment Stress Test + L4 Buyer-Conflict, Peer-Collusion, Qualification/Cert-Expiry & Subsidiary Contagion."""
from __future__ import annotations

import asyncio
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from cross_analysis import format_source_ratio
from multi_mcp_client import MultiMcpClient
from risk_time_split import analyze_risk_bundle_dual
from supplier_eval_model import analyze_certificate_expiry


_PUBLIC_CUSTODIAN_HINTS = (
    "香港中央结算",
    "HKSCC",
    "中国证券金融",
    "中央汇金",
    "全国社保基金",
    "社保基金",
    "养老保险基金",
    "证券投资基金",
    "交易型开放式指数",
    "ETF",
    "指数基金",
    "公募",
    "开放式基金",
    "混合型",
    "股票型",
    "资产管理计划",
    "集合资金信托",
    "其他股东",
    "其他投资者",
)


def _is_public_custodian(name: str) -> bool:
    s = (name or "").strip()
    if not s:
        return True
    upper = s.upper()
    return any(h.upper() in upper for h in _PUBLIC_CUSTODIAN_HINTS)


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


def _is_empty_or_err(raw: Any) -> bool:
    if raw is None:
        return True
    if isinstance(raw, dict):
        if "_error" in raw or raw.get("text") == "查询数据为空":
            return True
    return False


def _first_list(raw: Any) -> List[Dict[str, Any]]:
    obj = _as_res(raw)
    if _is_empty_or_err(obj):
        return []
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict) and x.get("text") != "查询数据为空"]
    if isinstance(obj, dict):
        for k in (
            "resultList", "items", "list", "rows", "records", "data",
            "punishmentList", "anomalyList", "mortgageInfoList", "brDetailList", "pledgePatentList",
        ):
            v = obj.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict) and x.get("text") != "查询数据为空"]
    return []


def _norm_addr(addr: str) -> str:
    return re.sub(r"[\s,，;；\-—()（）]+", "", addr or "").strip()


def _walk_graph_holders(
    nodes: Any,
    holders: Dict[str, int],
    controllers: set[str],
    *,
    default_level: int = 1,
    max_depth: int = 4,
) -> None:
    """Recursively collect 1–4 level holders & controllers from calStockHolderList / calHolderList."""
    if not isinstance(nodes, list) or default_level > max_depth:
        return
    for h in nodes:
        if not isinstance(h, dict):
            continue
        hn = _s(h.get("name"), "")
        lvl = _i(h.get("level")) or default_level
        if hn and hn != "-" and not _is_public_custodian(hn):
            holders[hn] = min(holders.get(hn, lvl), lvl)
            if h.get("isController") in (1, "1", True, "true"):
                controllers.add(hn)
        for child_key in ("calHolderList", "calStockHolderList", "holderList"):
            children = h.get(child_key)
            if isinstance(children, list) and children:
                _walk_graph_holders(children, holders, controllers, default_level=lvl + 1, max_depth=max_depth)


def _extract_profile(name: str, base_res: Any, g4_res: Any, person_res: Any) -> Dict[str, Any]:
    b = _as_res(base_res) if isinstance(base_res, dict) and "_error" not in base_res else {}
    info = b.get("base_info") if isinstance(b, dict) and isinstance(b.get("base_info"), dict) else (b if isinstance(b, dict) else {})
    g4 = _as_res(g4_res) if isinstance(g4_res, dict) and "_error" not in g4_res else {}
    holders: Dict[str, int] = {}
    controllers: set[str] = set()
    if isinstance(g4, dict):
        _walk_graph_holders(g4.get("calStockHolderList") or [], holders, controllers, default_level=1)
        _walk_graph_holders(g4.get("calHolderList") or [], holders, controllers, default_level=1)
    execs: set[str] = set()
    for p in _first_list(person_res):
        pn = _s(p.get("name"), "")
        if pn and pn != "-":
            execs.add(pn)
    lrep = _s(info.get("legalRepresentative") or info.get("legalPersonName"), "")
    if lrep and lrep != "-":
        execs.add(lrep)
    addr_raw = info.get("address") or info.get("regAddr") or info.get("regAddress") or info.get("addressValue")
    if isinstance(addr_raw, dict):
        addr = _s(addr_raw.get("value") or addr_raw.get("address"), "")
    else:
        addr = _s(addr_raw, "")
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
        reasons.append(f"共同实控人({'、'.join(shared_ctrl[:2])})")
    shared_h = sorted((set(a["holders"]) & set(b["holders"])) - {""})
    if shared_h:
        top_h = shared_h[0]
        reasons.append(f"共同1–4级股东({top_h}，股权关系第{a['holders'][top_h]}/{b['holders'][top_h]}层)")
    shared_e = sorted((set(a["execs"]) & set(b["execs"])) - {""})
    if shared_e:
        reasons.append(f"董监高/法定代表人交叉({'、'.join(shared_e[:2])})")
    if a["address"] and b["address"] and a["address"] != "-" and b["address"] != "-" and _norm_addr(a["address"]) == _norm_addr(b["address"]):
        reasons.append("注册地址完全一致")
    if a["phone"] and b["phone"] and a["phone"] != "-" and b["phone"] != "-" and a["phone"] == b["phone"]:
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
    hr_res: Any = None,
    ca_res: Any = None,
    xg_res: Any,
    pen_res: Any,
    anom_res: Any,
    mort_res: Any,
    sv_res: Any = None,
    tax_res: Any = None,
    bk_res: Any = None,
    qual_prof_res: Any,
    qual_ht_res: Any,
    qual_pol_res: Any = None,
    qual_eq_res: Any = None,
    fac_prof_res: Any,
    fac_cap_res: Any,
    fac_prod_res: Any,
    op_rank_res: Any = None,
    ch_ana_res: Any,
    ch_cust_res: Any,
    bid_res: Any,
    rec_res: Any = None,
) -> Dict[str, Any]:
    """Normalize multi-domain responses for a peer supplier with Dual-Track Risk & Cert Expiry."""
    b = _as_res(base_res) if isinstance(base_res, dict) and "_error" not in base_res else {}
    info = b.get("base_info") if isinstance(b, dict) and isinstance(b.get("base_info"), dict) else (b if isinstance(b, dict) else {})
    canon_name = _s(info.get("name") or info.get("entName") or peer_name, peer_name)
    op_status = _s(info.get("operStatus") or info.get("regStatus") or info.get("enterpriseStatus"), "-")
    reg_cap = _fmt_capital(info.get("regCapital") or info.get("registeredCapital") or info.get("regCap"))
    est_date = _s(info.get("establishDate") or info.get("estiblishTime") or info.get("foundTime"), "-")[:10]

    lt = _as_res(lit_res) if isinstance(lit_res, dict) and "_error" not in lit_res else {}
    lp = lt.get("profile") if isinstance(lt, dict) and isinstance(lt.get("profile"), dict) else (lt if isinstance(lt, dict) else {})
    hearings = _i(lp.get("caKaitingTotal") or lp.get("courtCount")) or len(_first_list(hr_res))
    judgments = _i(lp.get("jdTotal") or lp.get("judgmentCount")) or 0
    enforcement = _i(lp.get("enforcementTotal") or lp.get("executedCount")) or 0
    dishonest = _i(lp.get("edTotal") or lp.get("dishonestCount")) or 0
    restrictions = _i(lp.get("limitedTotal") or lp.get("limitHighCount")) or len(_first_list(xg_res))

    def _cnt_or_len(res_obj: Any, count_keys: Sequence[str] = ("total", "mortgageCount", "brCount", "punishmentCount", "anomalyCount")) -> int:
        o = _as_res(res_obj) if isinstance(res_obj, dict) and not _is_empty_or_err(res_obj) else {}
        if isinstance(o, dict):
            for ck in count_keys:
                if o.get(ck) is not None:
                    iv = _i(o.get(ck))
                    if iv is not None:
                        return iv
        return len(_first_list(res_obj))

    penalties = _cnt_or_len(pen_res)
    anomalies = _cnt_or_len(anom_res)
    mortgages = _cnt_or_len(mort_res)
    serious = _cnt_or_len(sv_res)
    tax_arrears = _cnt_or_len(tax_res)
    bankruptcy = _cnt_or_len(bk_res)

    # Dual-track risk analysis for this peer
    peer_dual = analyze_risk_bundle_dual(
        litigation_profile=lp,
        penalties=pen_res if not _is_empty_or_err(pen_res) else None,
        anomalies=anom_res if not _is_empty_or_err(anom_res) else None,
        serious_violations=sv_res if not _is_empty_or_err(sv_res) else None,
        consumption_restrictions=xg_res if not _is_empty_or_err(xg_res) else None,
        tax_arrears=tax_res if not _is_empty_or_err(tax_res) else None,
        court_hearings=hr_res if not _is_empty_or_err(hr_res) else None,
        court_announcements=ca_res if not _is_empty_or_err(ca_res) else None,
        bankruptcy=bk_res if not _is_empty_or_err(bk_res) else None,
        chattel_mortgage=mort_res if not _is_empty_or_err(mort_res) else None,
    )

    qp = _as_res(qual_prof_res) if isinstance(qual_prof_res, dict) and not _is_empty_or_err(qual_prof_res) else {}
    ht_rows = _first_list(qual_ht_res)
    pol_rows = _first_list(qual_pol_res)
    eq_rows = _first_list(qual_eq_res)
    eq_total = _cnt_or_len(qual_eq_res, ("total",))

    fp = _as_res(fac_prof_res) if isinstance(fac_prof_res, dict) and not _is_empty_or_err(fac_prof_res) else {}
    fc = _as_res(fac_cap_res) if isinstance(fac_cap_res, dict) and not _is_empty_or_err(fac_cap_res) else {}
    fprod = _as_res(fac_prod_res) if isinstance(fac_prod_res, dict) and not _is_empty_or_err(fac_prod_res) else {}
    fp_d = fp if isinstance(fp, dict) else {}
    fc_d = fc if isinstance(fc, dict) else {}
    fprod_d = fprod if isinstance(fprod, dict) else {}

    factory_lines = _s(
        fc_d.get("assemblyLine") or fc_d.get("productionLineCount") or fc_d.get("lineCount") or fp_d.get("assemblyLine"),
        "-",
    )
    factory_products = _i(fprod_d.get("mainProductCount") or fprod_d.get("productCount") or fprod_d.get("total")) or len(_first_list(fac_prod_res))
    factory_scale = _s(fp_d.get("factoryScale") or fp_d.get("staffSize"), "-")
    factory_workers = _s(fc_d.get("boarderStaffNumber") or fc_d.get("workerCount") or factory_scale, "-")
    monthly_prod = _s(fp_d.get("monthlyProductionAmountValue") or fc_d.get("monthlyProductionAmountValue"), "-")
    dev_list = fc_d.get("mainDeviceList") if isinstance(fc_d.get("mainDeviceList"), list) else []
    if dev_list:
        dev_names = [
            _s(d.get("equipName") if isinstance(d, dict) else d, "")
            for d in dev_list[:4]
        ]
        factory_equip = "、".join(x for x in dev_names if x and x != "-") or "-"
    else:
        factory_equip = _s(fc_d.get("mainEquipment") or fc_d.get("equipment"), "-")

    raw_fc_certs = fc_d.get("managementSystemCertification") or fc_d.get("enterpriseCertification") or fp_d.get("certification")
    if isinstance(raw_fc_certs, list):
        iso_cert = "、".join(
            str(x) for x in raw_fc_certs
            if x and "已核" not in str(x) and "保障" not in str(x) and "未认证" not in str(x) and "手机" not in str(x)
        )[:48] or "-"
    else:
        iso_cert = _s(raw_fc_certs, "-")

    peer_cert_exp = analyze_certificate_expiry(
        qual_profile=qp if isinstance(qp, dict) else {},
        hitech_list=ht_rows,
        pollution_list=pol_rows,
        enterprise_quals=eq_rows,
        enterprise_quals_total=eq_total,
        factory_certs=raw_fc_certs,
    )
    cert_total = peer_cert_exp.get("total_certificates")
    if iso_cert == "-" and peer_cert_exp.get("cert_types"):
        iso_cert = "、".join((peer_cert_exp.get("cert_types") or [])[:3])

    rank_rows = _first_list(op_rank_res)
    rankings_total = _cnt_or_len(op_rank_res, ("total",))
    top_ranking = "-"
    if rank_rows:
        r0 = rank_rows[0]
        rnm = _s(r0.get("rankingListName"), "")
        rpos = _s(r0.get("rank"), "")
        if rnm:
            top_ranking = f"{rnm} #{rpos}" if (rpos and rpos != "-") else rnm

    ch_a = _as_res(ch_ana_res) if isinstance(ch_ana_res, dict) and not _is_empty_or_err(ch_ana_res) else {}
    ch_nodes = 0
    if isinstance(ch_a, dict):
        for k in ("channelCount", "total", "customerCount", "supplierCount", "dealerCount"):
            iv = _i(ch_a.get(k))
            if iv:
                ch_nodes = max(ch_nodes, iv)
    cust_rows = _first_list(ch_cust_res)
    bid_rows = _first_list(bid_res)
    dedup_bids = list({(x.get("biddingId") or x.get("title") or idx): x for idx, x in enumerate(bid_rows)}.values())

    rec_d = _as_res(rec_res) if isinstance(rec_res, dict) and not _is_empty_or_err(rec_res) else {}
    rec_jobs = _i(rec_d.get("recruitingCurrentCount")) if isinstance(rec_d, dict) else 0

    return {
        "name": canon_name,
        "is_primary": False,
        "dry_run": False,
        "operating_status": op_status,
        "registered_capital": reg_cap,
        "establish_date": est_date,
        "hitech_count": len(ht_rows),
        "cert_total": cert_total,
        "enterprise_qual_total": eq_total,
        "iso_cert": iso_cert,
        "hearings_count": hearings,
        "judgments_count": judgments,
        "enforcement_count": enforcement,
        "dishonest_count": dishonest,
        "restriction_count": restrictions,
        "penalties_count": penalties,
        "anomalies_count": anomalies,
        "serious_violation_count": serious,
        "bankruptcy_count": bankruptcy,
        "tax_arrear_count": tax_arrears,
        "mortgages_count": mortgages,
        "factory_lines": factory_lines,
        "factory_products": factory_products,
        "factory_workers": factory_workers,
        "factory_scale": factory_scale,
        "factory_equipment": factory_equip,
        "monthly_production": monthly_prod,
        "channel_nodes": ch_nodes,
        "customers_count": len(cust_rows),
        "bidding_count": len(dedup_bids),
        "recruitment_jobs": rec_jobs or 0,
        "rankings_total": rankings_total,
        "top_ranking": top_ranking,
        "risk_dual_track": peer_dual,
        "cert_expiry": peer_cert_exp,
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
    await client.warmup(["enterprise", "risk", "qualification", "factory", "operation", "channel", "bidding", "recruitment"])
    calls: list[tuple[str, str, str, Dict[str, Any]]] = []
    for idx, pname in enumerate(peer_names):
        mk = {"matchKeyword": pname, "keywordType": "name"}
        if pname not in existing_base_map:
            calls.append((f"pb_base_{idx}", "enterprise", "enterprise_get_enterprise_base_info", {"keyword": pname}))
        calls.extend([
            (f"pb_lit_{idx}", "risk", "risk_insight_litigation_risk_profile", mk),
            (f"pb_hr_{idx}", "risk", "risk_insight_court_hearings", {**mk, "pageIndex": 1, "pageSize": 50}),
            (f"pb_ca_{idx}", "risk", "risk_insight_court_announcements", {**mk, "pageIndex": 1, "pageSize": 20}),
            (f"pb_xg_{idx}", "risk", "risk_insight_consumption_restrictions", {**mk, "pageIndex": 1, "pageSize": 10}),
            (f"pb_pen_{idx}", "risk", "risk_insight_penalties", mk),
            (f"pb_anom_{idx}", "risk", "risk_insight_business_anomalies", mk),
            (f"pb_mort_{idx}", "risk", "risk_insight_chattel_mortgage", mk),
            (f"pb_sv_{idx}", "risk", "risk_insight_serious_violations", mk),
            (f"pb_tax_{idx}", "risk", "risk_insight_tax_arrears", {**mk, "pageIndex": 1, "pageSize": 10}),
            (f"pb_bk_{idx}", "risk", "risk_insight_bankruptcy", mk),
            (f"pb_qp_{idx}", "qualification", "qualification_bigdata_qualification_certificate_profile", mk),
            (f"pb_qht_{idx}", "qualification", "qualification_bigdata_hitech_enterprise_cert", {**mk, "pageIndex": 1, "pageSize": 10}),
            (f"pb_qpol_{idx}", "qualification", "qualification_bigdata_pollution_permit", {**mk, "pageIndex": 1, "pageSize": 10}),
            (f"pb_qeq_{idx}", "qualification", "qualification_bigdata_enterprise_qualifications", {**mk, "pageIndex": 1, "pageSize": 10}),
            (f"pb_fp_{idx}", "factory", "factory_insight_factory_profile", mk),
            (f"pb_fc_{idx}", "factory", "factory_insight_factory_capabilities", mk),
            (f"pb_fprod_{idx}", "factory", "factory_insight_factory_product_stats", mk),
            (f"pb_ork_{idx}", "operation", "operation_insight_enterprise_rankings", {**mk, "pageIndex": 1, "pageSize": 10}),
            (f"pb_cha_{idx}", "channel", "channel_insight_channel_analysis", mk),
            (f"pb_chc_{idx}", "channel", "channel_insight_enterprise_customers", {**mk, "pageIndex": 1, "pageSize": 10}),
            (f"pb_bid_{idx}", "bidding", "bid_bigdata_bidding_info", {**mk, "pageIndex": 1, "pageSize": 20}),
            (f"pb_rec_{idx}", "recruitment", "recruitment_employer_profile", mk),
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
                hr_res=pb_res.get(f"pb_hr_{idx}"),
                ca_res=pb_res.get(f"pb_ca_{idx}"),
                xg_res=pb_res.get(f"pb_xg_{idx}"),
                pen_res=pb_res.get(f"pb_pen_{idx}"),
                anom_res=pb_res.get(f"pb_anom_{idx}"),
                mort_res=pb_res.get(f"pb_mort_{idx}"),
                sv_res=pb_res.get(f"pb_sv_{idx}"),
                tax_res=pb_res.get(f"pb_tax_{idx}"),
                bk_res=pb_res.get(f"pb_bk_{idx}"),
                qual_prof_res=pb_res.get(f"pb_qp_{idx}"),
                qual_ht_res=pb_res.get(f"pb_qht_{idx}"),
                qual_pol_res=pb_res.get(f"pb_qpol_{idx}"),
                qual_eq_res=pb_res.get(f"pb_qeq_{idx}"),
                fac_prof_res=pb_res.get(f"pb_fp_{idx}"),
                fac_cap_res=pb_res.get(f"pb_fc_{idx}"),
                fac_prod_res=pb_res.get(f"pb_fprod_{idx}"),
                op_rank_res=pb_res.get(f"pb_ork_{idx}"),
                ch_ana_res=pb_res.get(f"pb_cha_{idx}"),
                ch_cust_res=pb_res.get(f"pb_chc_{idx}"),
                bid_res=pb_res.get(f"pb_bid_{idx}"),
                rec_res=pb_res.get(f"pb_rec_{idx}"),
            )
        )
    return out


async def _probe_peer_benchmarks_only_async(enterprise: str, peer_suppliers: Sequence[str]) -> List[Dict[str, Any]]:
    async with MultiMcpClient() as client:
        await client.warmup(["enterprise", "risk", "qualification", "factory", "operation", "channel", "bidding", "recruitment"])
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
    primary_qual: Optional[Mapping[str, Any]] = None,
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
        raw_ratio = inv.get("持股比例") or inv.get("投资比例") or inv.get("ratio")
        sub_targets.append({
            "name": nm,
            "ratio": format_source_ratio(raw_ratio),
            "status": _s(inv.get("经营状态") or inv.get("operStatus")),
        })

    async with MultiMcpClient() as client:
        warmup_domains = ["enterprise", "risk", "bidding", "qualification", "channel"]
        if peer_suppliers:
            warmup_domains.extend(["factory", "operation", "recruitment"])
        await client.warmup(warmup_domains)

        resolved_peers = await _resolve_peer_names(client, peer_suppliers, enterprise) if peer_suppliers else []
        compare_targets: List[tuple[str, str]] = []
        seen_c: set[str] = {enterprise}
        resolved_buyer = ""
        if buyer_company and buyer_company.strip() and buyer_company.strip() not in seen_c:
            bc_list = await _resolve_peer_names(client, [buyer_company.strip()], enterprise)
            bc = bc_list[0] if bc_list else buyer_company.strip()
            resolved_buyer = bc
            seen_c.add(bc)
            compare_targets.append((bc, "招标/采购甲方"))
        for ps in resolved_peers:
            if ps and ps not in seen_c and len(compare_targets) < min(max_entities, 8):
                seen_c.add(ps)
                compare_targets.append((ps, "指定竞标/同行供应商"))

        has_pre_qual = bool(primary_qual and (primary_qual.get("profile") or primary_qual.get("hitech_list")))
        calls: list[tuple[str, str, str, Dict[str, Any]]] = [
            ("s_base", "enterprise", "enterprise_get_enterprise_base_info", {"keyword": enterprise}),
            ("s_g4", "enterprise", "enterprise_get_four_level_graph", {"matchKeyword": enterprise, "keywordType": "name"}),
            ("s_person", "enterprise", "enterprise_get_enterprise_main_person_info", {"keyword": enterprise}),
            ("s_bid", "bidding", "bid_bigdata_bidding_info", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 20}),
            ("s_cust", "channel", "channel_insight_enterprise_customers", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 10}),
        ]
        if not has_pre_qual:
            calls.extend([
                ("s_qual_prof", "qualification", "qualification_bigdata_qualification_certificate_profile", {"matchKeyword": enterprise, "keywordType": "name"}),
                ("s_qual_ht", "qualification", "qualification_bigdata_hitech_enterprise_cert", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 10}),
                ("s_qual_pol", "qualification", "qualification_bigdata_pollution_permit", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 10}),
                ("s_qual_eq", "qualification", "qualification_bigdata_enterprise_qualifications", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 10}),
            ])
        for idx, sub in enumerate(sub_targets):
            snm = sub["name"]
            calls.extend([
                (f"sub_sc_{idx}", "risk", "enterprise_risk_insight_score", {"matchKeyword": snm, "keywordType": "name"}),
                (f"sub_lt_{idx}", "risk", "risk_insight_litigation_risk_profile", {"matchKeyword": snm, "keywordType": "name"}),
                (f"sub_xg_{idx}", "risk", "risk_insight_consumption_restrictions", {"matchKeyword": snm, "keywordType": "name", "pageIndex": 1, "pageSize": 5}),
            ])
        res = await client.call_many(calls)

        sup_prof = _extract_profile(enterprise, res.get("s_base"), res.get("s_g4"), res.get("s_person"))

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
                "risk_score": _s(sc.get("score") or sc.get("riskScore") or sc.get("risk_score")) if isinstance(sc, dict) else "-",
                "risk_flags": "、".join(flags) or "已查询记录中未见暂停准入事项",
                "severity": "高关注" if (sx > 0 or xg > 0) else ("中关注" if has_risk else "提示参考"),
                "has_contagion": has_risk,
            })

        if has_pre_qual and isinstance(primary_qual, Mapping):
            qp = dict(primary_qual.get("profile") or {})
            ht_rows = list(primary_qual.get("hitech_list") or [])
            pol_rows = list(primary_qual.get("pollution_list") or [])
            eq_rows = list(primary_qual.get("enterprise_quals") or [])
            eq_total = _i(primary_qual.get("enterprise_quals_total")) or len(eq_rows)
        else:
            qp_raw = _as_res(res.get("s_qual_prof"))
            qp = qp_raw if isinstance(qp_raw, dict) and not _is_empty_or_err(qp_raw) else {}
            ht_rows = _first_list(res.get("s_qual_ht"))
            pol_rows = _first_list(res.get("s_qual_pol"))
            eq_rows = _first_list(res.get("s_qual_eq"))
            eq_total = _i((res.get("s_qual_eq") or {}).get("total") if isinstance(res.get("s_qual_eq"), dict) else None) or len(eq_rows)

        cert_exp = analyze_certificate_expiry(
            qual_profile=qp,
            hitech_list=ht_rows,
            pollution_list=pol_rows,
            enterprise_quals=eq_rows,
            enterprise_quals_total=eq_total,
        )

        cust_rows = _first_list(res.get("s_cust"))
        dedup_bids = list({(b.get("biddingId") or b.get("title") or idx): b for idx, b in enumerate(bid_rows)}.values())
        cust_names = list(dict.fromkeys(
            nm for x in cust_rows
            for nm in [_s(x.get("customName") or x.get("customerName") or x.get("name") or x.get("entName"), "")]
            if nm and nm != "-"
        ))

        ht_latest_disp = "-"
        if cert_exp.get("hitech_latest_id") and cert_exp.get("hitech_latest_id") != "-":
            ht_latest_disp = f"{cert_exp['hitech_latest_id']}（到期 {cert_exp.get('hitech_latest_expire', '-')}）"

        qual_summary = {
            "hitech_count": cert_exp.get("hitech_total", len(ht_rows)),
            "hitech_active_count": cert_exp.get("hitech_active_count", 0),
            "hitech_latest": ht_latest_disp,
            "cert_total": str(cert_exp["total_certificates"]) if cert_exp.get("total_certificates") is not None else "-",
            "certs_this_year": cert_exp.get("certs_this_year"),
            "enterprise_qual_total": cert_exp.get("enterprise_qual_total", eq_total),
            "pollution_status": cert_exp.get("pollution_status", "-"),
            "cert_expiry_level": cert_exp.get("warning_level", "-"),
            "cert_expiry_headline": cert_exp.get("warning_headline", "-"),
            "top_customers": "、".join(cust_names[:5]) or "-",
        }
        bidding_summary = {
            "bid_count": len(dedup_bids),
            "top_buyers": "、".join(f"{k}({v}次)" for k, v in sorted(bid_buyers.items(), key=lambda x: -x[1])[:5]) or "-",
        }

    return {
        "probed_entities": len(compare_targets) + len(sub_targets),
        "buyer_checked": resolved_buyer or buyer_company.strip(),
        "compare_targets": [{"name": cn, "role": cr} for cn, cr in compare_targets],
        "conflict_and_collusion": conflict_links,
        "subsidiary_contagion": sub_contagion,
        "qual_summary": qual_summary,
        "cert_expiry": cert_exp,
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
    primary_qual: Optional[Mapping[str, Any]] = None,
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
                primary_qual=primary_qual,
            )
        )
    except Exception as exc:
        return {"probed_entities": 0, "conflict_and_collusion": [], "subsidiary_contagion": [], "qual_summary": {}, "bidding_summary": {}, "errors": [f"供应商关联穿透异常: {exc}"]}


def _dry_run_supplier_forensics(enterprise: str, buyer_company: str = "") -> Dict[str, Any]:
    buyer_lbl = buyer_company or "示例核心采购方股份有限公司"
    return {
        "dry_run": True,
        "buyer_checked": buyer_lbl,
        "summary_kpis": {
            "stress_alerts": 2,
            "conflict_links": 1,
            "probed_entities": 3,
            "contagion_alerts": 1,
            "bid_records": 5,
            "hitech_certs": 2,
            "cert_alerts": 1,
        },
        "stress_checks": [
            {
                "dimension": "证照有效期与续证风险",
                "signal_a": "高企认证（GR20234400SAMPLE）有效期内，排污许可在期有效（样例）",
                "signal_b": "高企认证距到期不足 90 天（剩余 45 天），合作期间证照可能到期（样例）",
                "severity": "高关注",
                "audit_action": "准入前核验最新高企复审公示或续证受理回执，纳入季度续证监控台账",
            },
            {
                "dimension": "近期及历史司法记录核查",
                "signal_a": "近12个月须暂停准入事项 0 项、近12个月被执行 0 条、当前有效动产抵押 0 条（样例）",
                "signal_b": "仅存在12月前历史被执行 1 条及历史抵押 1 笔，距评估日已超过12个月（样例）",
                "severity": "提示参考",
                "audit_action": "12个月以前的已结记录供评审参考。核验近12个月的1条开庭记录及其进展。",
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
            "hitech_count": 2,
            "hitech_active_count": 1,
            "hitech_latest": "GR20234400SAMPLE（临期 45 天）",
            "cert_total": "18",
            "enterprise_qual_total": 4,
            "pollution_status": "在期有效（至 2029-06-30）",
            "cert_expiry_level": "90日内临期预警",
            "cert_expiry_headline": "高企认证剩余 45 天到期（样例）",
            "top_customers": "示例整车制造厂、示例智能装备公司",
        },
        "bidding_summary": {
            "bid_count": 5,
            "top_buyers": f"{buyer_lbl}(3次)、示例集团采购中心(2次)",
        },
        "probe_errors": [],
        "methodology": "样例核查近期风险、较早的已结案件、证照有效期、履约能力与采购方利益冲突。由采购委员会根据核查结果评分。",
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

    factory = model.get("factory_clues") or {}
    channel = model.get("channel_facts") or {}
    risk_dual = model.get("risk_dual_track") or (report or {}).get("risk_dual_track") or {}
    rdims = risk_dual.get("dimensions") if isinstance(risk_dual.get("dimensions"), Mapping) else {}
    cert_exp = model.get("cert_expiry") or (report or {}).get("cert_expiry") or {}
    veto_hits = [v for v in (model.get("veto_checks") or []) if isinstance(v, Mapping) and v.get("triggered")]

    # L3 Fulfillment Stress Test (Dual-Track Risk + Cert Expiry aware!)
    stress_checks: List[Dict[str, str]] = []
    if veto_hits:
        stress_checks.append({
            "dimension": "须暂缓准入的事项与供货中断风险",
            "signal_a": f"基础产能线索：{factory.get('产线数', '-')} / 主要产品 {factory.get('主要产品数', '-')}",
            "signal_b": f"有 {len(veto_hits)} 项须暂停准入（{'、'.join(str(v.get('item')) for v in veto_hits[:3])}）",
            "severity": "高关注",
            "audit_action": "一票重点核验账户是否被查封/冻结，核查失信限高是否影响签订与开票履约",
        })

    # Certificate Expiry / 断证预警 Stress Check
    cert_alerts = list(cert_exp.get("alerts") or [])
    if cert_alerts:
        top_al = cert_alerts[0]
        stress_checks.append({
            "dimension": "重要证照到期与续证情况",
            "signal_a": f"认证总览 {cert_exp.get('total_certificates', '-')} 项 ｜ 企业资质 {cert_exp.get('enterprise_qual_total', 0)} 项",
            "signal_b": f"检出 {len(cert_alerts)} 项证照效期预警：{cert_exp.get('warning_headline', '-')}",
            "severity": "高关注" if (cert_exp.get("expiring_90d_count") or cert_exp.get("expired_unrenewed_count")) else "中关注",
            "audit_action": str(top_al.get("action") or "核验临期/已过期证照的续证受理回执或实际生产子公司持证原件"),
        })

    # Dual-Track Chattel Mortgage & Litigation Check
    mt_cur = int((rdims.get("chattel_mortgage") or {}).get("current") or 0)
    mt_hist = int((rdims.get("chattel_mortgage") or {}).get("historical") or 0)
    hr_cur = int((rdims.get("court_hearings") or {}).get("current") or 0)
    hr_tot = int((rdims.get("court_hearings") or {}).get("total") or 0)
    enf_cur = int((rdims.get("enforcement") or {}).get("current") or 0)
    enf_hist = int((rdims.get("enforcement") or {}).get("historical") or 0)

    if mt_cur > 0 or enf_cur > 0:
        stress_checks.append({
            "dimension": "近12月资产受限与执行对排产的挤压",
            "signal_a": f"工厂平台主要产品/产线：{factory.get('主要产品数', '-')} / {factory.get('产线数', '-')}",
            "signal_b": f"当前有效动产抵押 {mt_cur} 笔 / 近12月被执行 {enf_cur} 条 / 近12月开庭 {hr_cur} 条",
            "severity": "高关注" if enf_cur > 0 else "中关注",
            "audit_action": "现场审厂核对抵押设备清单与近12月执行案进展，确认无关键机台查封或停产风险",
        })
    elif hr_cur > 0 or enf_hist > 0 or mt_hist > 0:
        stress_checks.append({
            "dimension": "近期诉讼进展与较早的已结记录",
            "signal_a": f"当前未见须暂停准入或附条件考察的事项（当前有效动产抵押 0 笔、近12月被执行 0 条）",
            "signal_b": f"近12月/当年开庭 {hr_cur} 条（累计 {hr_tot} 条）；12月前历史被执行 {enf_hist} 条、历史动产抵押 {mt_hist} 笔已过窗口",
            "severity": "提示参考",
            "audit_action": "抽查近12个月的主要知识产权诉讼和大额商事诉讼，核实是否影响供货",
        })

    # Creditor-applicant bankruptcy signal (downstream receivable stress)
    bk_app_cur = int((rdims.get("bankruptcy") or {}).get("as_applicant_current") or 0)
    bk_app_hist = int((rdims.get("bankruptcy") or {}).get("as_applicant_historical") or 0)
    if bk_app_cur > 0:
        stress_checks.append({
            "dimension": "下游客户破产应收账款传导监测",
            "signal_a": "未查到供应商自身被申请破产的记录",
            "signal_b": f"近12月作为债权申请人对下游债务人提起破产申请 {bk_app_cur} 起（历史另 {bk_app_hist} 起）",
            "severity": "中关注",
            "audit_action": "核查标的应收账款坏账计提比例及现金流充裕度，确认下游回款违约不影响原材料备货",
        })

    if not stress_checks:
        stress_checks.append({
            "dimension": "经营合规与账期承压常规核查",
            "signal_a": f"渠道特征：{'、'.join(f'{k}={v}' for k, v in list(channel.items())[:2]) or '常规'}",
            "signal_b": "公开记录中未发现须暂停准入的事项或设备受限情况",
            "severity": "提示参考",
            "audit_action": "驻厂核验近12个月完税证明、水电产出单与实际开机率",
        })

    probe_result = probe_result or {}
    conflicts = list(probe_result.get("conflict_and_collusion") or [])
    sub_contagion = list(probe_result.get("subsidiary_contagion") or [])
    qual_summary = dict(probe_result.get("qual_summary") or {})
    if not qual_summary and cert_exp:
        qual_summary = {
            "hitech_count": cert_exp.get("hitech_total", 0),
            "hitech_active_count": cert_exp.get("hitech_active_count", 0),
            "hitech_latest": f"{cert_exp.get('hitech_latest_id', '-')}（到期 {cert_exp.get('hitech_latest_expire', '-')}）" if cert_exp.get("hitech_latest_id", "-") != "-" else "-",
            "cert_total": str(cert_exp["total_certificates"]) if cert_exp.get("total_certificates") is not None else "-",
            "enterprise_qual_total": cert_exp.get("enterprise_qual_total", 0),
            "pollution_status": cert_exp.get("pollution_status", "-"),
            "cert_expiry_level": cert_exp.get("warning_level", "-"),
            "cert_expiry_headline": cert_exp.get("warning_headline", "-"),
            "top_customers": "-",
        }
    bid_summary = dict(probe_result.get("bidding_summary") or {})
    buyer_checked = str(probe_result.get("buyer_checked") or buyer_company or "").strip()

    return {
        "dry_run": False,
        "buyer_checked": buyer_checked,
        "compare_targets": list(probe_result.get("compare_targets") or []),
        "summary_kpis": {
            "stress_alerts": len(stress_checks),
            "conflict_links": len(conflicts),
            "probed_entities": int(probe_result.get("probed_entities") or 0),
            "contagion_alerts": sum(1 for s in sub_contagion if s.get("has_contagion")),
            "bid_records": int(bid_summary.get("bid_count") or 0),
            "hitech_certs": int(qual_summary.get("hitech_count") or 0),
            "cert_alerts": len(cert_alerts),
        },
        "stress_checks": stress_checks,
        "conflict_and_collusion": conflicts,
        "subsidiary_contagion": sub_contagion,
        "qual_summary": qual_summary,
        "bidding_summary": bid_summary,
        "probe_errors": list(probe_result.get("errors") or []),
        "methodology": "核查当前及近12个月风险、较早的已结记录、证照有效期、履约能力和子公司风险。排查采购方利益冲突时排除港股通及公募 ETF 等托管账户。由采购委员会评分。",
    }
