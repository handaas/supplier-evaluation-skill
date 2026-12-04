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
        reasons.append(f"共同1–4级股东({top_h} [L{a['holders'][top_h]}/L{b['holders'][top_h]}])")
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

    compare_targets: List[tuple[str, str]] = []
    seen_c: set[str] = {enterprise}
    if buyer_company and buyer_company.strip() and buyer_company.strip() not in seen_c:
        bc = buyer_company.strip()
        seen_c.add(bc)
        compare_targets.append((bc, "招标/采购甲方"))
    for p in peer_suppliers:
        ps = str(p or "").strip()
        if ps and ps not in seen_c and len(compare_targets) < min(max_entities, 7):
            seen_c.add(ps)
            compare_targets.append((ps, "指定竞标/同行供应商"))

    async with MultiMcpClient() as client:
        await client.warmup(["enterprise", "risk", "bidding", "qualification", "channel"])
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
        for idx, (cname, crole) in enumerate(compare_targets):
            c_prof = _extract_profile(cname, cmp_res.get(f"cmp_b_{idx}"), cmp_res.get(f"cmp_g4_{idx}"), cmp_res.get(f"cmp_p_{idx}"))
            hit = _compare_profiles(sup_prof, c_prof, crole)
            if hit:
                conflict_links.append(hit)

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
        "methodology": "【样例演练】结合 L3 履约承压信号交叉核验与 L4 采购方利益冲突/同行疑似陪标穿透、资质与中标历史核查；保留采购委员会人工打分权。",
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
        "methodology": "结合 L3 履约压力交叉检查与 L4 采购方利益关联/同行疑似陪标穿透、资质证书及招投标履历核查；不生成系统替代表决分，评审打分权完全保留予采购委员会。",
    }
