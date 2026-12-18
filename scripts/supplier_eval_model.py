#!/usr/bin/env python3
"""Supplier Admission Weighted Matrix, Dual-Track Redline Gate & Cert Expiry model for supplier-evaluation-skill."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from risk_time_split import parse_date_str


PEER_RUBRIC_WEIGHTS: Tuple[Tuple[str, str, float], ...] = (
    ("compliance_credit", "司法记录与合规情况", 0.30),
    ("capital_tenure", "主体资信与权威背书", 0.15),
    ("qualification", "高新资质与证照效期", 0.20),
    ("factory_capacity", "产线产能与工厂信号", 0.15),
    ("channel_bidding", "渠道生态与招投标履历", 0.10),
    ("stability", "资产稳健与用工活力", 0.10),
)

_PRIORITY_CERT_KEYWORDS: Tuple[str, ...] = (
    "ISO9001",
    "质量管理体系",
    "汽车行业质量管理体系",
    "IATF16949",
    "ISO/TS16949",
    "环境管理体系",
    "职业健康安全",
    "信息安全管理体系",
    "能源管理体系",
    "两化融合",
    "绿色工厂",
    "航空业质量管理体系",
    "医疗器械质量管理体系",
    "CCC",
    "CE",
    "UL",
)


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    t = " ".join(str(v).split())
    return t or default


def _i(v: Any) -> Optional[int]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    m = re.search(r"-?\d+", str(v).replace(",", ""))
    return int(m.group()) if m else None


# --------------------------------------------------------------------------- #
# Certificate Expiry & Qualification Cliff Tracking (断证预警)
# --------------------------------------------------------------------------- #

def _extract_cert_types(qual_profile: Mapping[str, Any], factory_certs: Any) -> List[str]:
    raw_types: List[str] = []
    if isinstance(qual_profile, Mapping):
        for item in (qual_profile.get("certTypeList") or qual_profile.get("cert_type_list") or []):
            t = _s(item, "")
            if t and t != "-":
                raw_types.append(t)
    if isinstance(factory_certs, (list, tuple)):
        for item in factory_certs:
            t = _s(item, "")
            if t and t != "-" and "已核" not in t and "保障" not in t and "未认证" not in t and "手机" not in t:
                raw_types.append(t)
    elif isinstance(factory_certs, str) and factory_certs.strip() not in ("", "-"):
        for part in re.split(r"[;；、,，]+", factory_certs):
            t = part.strip()
            if t and t != "-":
                raw_types.append(t)

    dedup: List[str] = list(dict.fromkeys(raw_types))
    priority: List[str] = []
    rest: List[str] = []
    for t in dedup:
        if any(kw.lower() in t.lower() for kw in _PRIORITY_CERT_KEYWORDS):
            priority.append(t)
        else:
            rest.append(t)
    return (priority + rest)[:12]


def analyze_certificate_expiry(
    *,
    qual_profile: Optional[Mapping[str, Any]] = None,
    hitech_list: Optional[Sequence[Mapping[str, Any]]] = None,
    pollution_list: Optional[Sequence[Mapping[str, Any]]] = None,
    enterprise_quals: Optional[Sequence[Mapping[str, Any]]] = None,
    enterprise_quals_total: Optional[int] = None,
    factory_certs: Any = None,
    ref_date: Optional[dt.date] = None,
) -> Dict[str, Any]:
    """Analyze qualification coverage and certificate expiry / 断证预警 (90d / 180d / expired)."""
    ref = ref_date or dt.date.today()
    qp = qual_profile if isinstance(qual_profile, Mapping) else {}
    total_certs = _i(
        qp.get("certificateCount")
        or qp.get("certificate_count")
        or qp.get("total")
        or qp.get("certCount")
        or qp.get("qualCount")
    )
    certs_this_year = _i(qp.get("certNumberThisYear") or qp.get("cert_number_this_year"))
    cert_types = _extract_cert_types(qp, factory_certs)

    eq_rows = [dict(x) for x in (enterprise_quals or []) if isinstance(x, Mapping)]
    eq_total = enterprise_quals_total if enterprise_quals_total is not None else len(eq_rows)
    eq_highlights: List[str] = []
    for row in eq_rows:
        lvl = _s(row.get("qualificationLevel"), "")
        qtype = _s(row.get("qualificationType") or row.get("qualificationClasses"), "")
        tag = f"{lvl}·{qtype}" if (lvl and lvl != "-" and qtype and qtype != "-") else (qtype or lvl)
        if tag and tag != "-" and tag not in eq_highlights:
            eq_highlights.append(tag)

    alerts: List[Dict[str, Any]] = []
    cert_records: List[Dict[str, Any]] = []
    expiring_90d = 0
    expiring_180d = 0
    expired_unrenewed = 0

    def _process_group(rows: Sequence[Mapping[str, Any]], group_label: str) -> Dict[str, Any]:
        nonlocal expiring_90d, expiring_180d, expired_unrenewed
        parsed: List[Dict[str, Any]] = []
        for r in rows or []:
            if not isinstance(r, Mapping):
                continue
            cid = _s(r.get("certId") or r.get("certificateNo") or r.get("licenseNo"), "-")
            ctype = _s(r.get("certType") or group_label, group_label)
            auth = _s(r.get("certAuthority") or r.get("agency"), "-")
            pub_raw = _s(r.get("certPublishTime") or r.get("publishDate"), "-")
            exp_raw = _s(r.get("certExpireTime") or r.get("expireDate") or r.get("endDate"), "-")
            status_raw = _s(r.get("certStatus") or r.get("status"), "-")
            exp_d = parse_date_str(exp_raw)
            pub_d = parse_date_str(pub_raw)
            days_left = (exp_d - ref).days if exp_d else None
            is_expired_status = any(w in status_raw for w in ("过期", "失效", "注销", "撤销", "吊销"))
            is_active = (not is_expired_status) and (days_left is None or days_left >= 0)
            parsed.append({
                "cert_type": ctype,
                "cert_id": cid,
                "authority": auth,
                "publish_date": pub_d.isoformat() if pub_d else pub_raw,
                "expire_date": exp_d.isoformat() if exp_d else exp_raw,
                "days_left": days_left,
                "raw_status": status_raw,
                "is_active": is_active,
                "_sort_key": exp_d or pub_d or dt.date(1970, 1, 1),
            })

        parsed.sort(key=lambda x: x["_sort_key"], reverse=True)
        active_list = [x for x in parsed if x["is_active"]]
        expired_list = [x for x in parsed if not x["is_active"]]

        if active_list:
            for item in active_list:
                dl = item["days_left"]
                if dl is not None and dl <= 90:
                    expiring_90d += 1
                    alvl = "紧急临期（≤90天）"
                    action = f"证书距到期仅剩 {dl} 天（{item['expire_date']}），准入签约前须核验复审公示或续证受理回执，确认供货期间证照有效。"
                    alerts.append({
                        "cert_type": item["cert_type"],
                        "cert_id": item["cert_id"],
                        "authority": item["authority"],
                        "publish_date": item["publish_date"],
                        "expire_date": item["expire_date"],
                        "days_left": dl,
                        "status": f"剩余 {dl} 天到期",
                        "alert_level": alvl,
                        "severity": "高关注",
                        "action": action,
                    })
                elif dl is not None and dl <= 180:
                    expiring_180d += 1
                    alvl = "临期提示（91–180天）"
                    action = f"证书将于 {dl} 天后到期（{item['expire_date']}），建议纳入季度续证跟踪台账。"
                    alerts.append({
                        "cert_type": item["cert_type"],
                        "cert_id": item["cert_id"],
                        "authority": item["authority"],
                        "publish_date": item["publish_date"],
                        "expire_date": item["expire_date"],
                        "days_left": dl,
                        "status": f"剩余 {dl} 天到期",
                        "alert_level": alvl,
                        "severity": "中关注",
                        "action": action,
                    })
                else:
                    alvl = "在期有效"
                rec = {k: v for k, v in item.items() if k != "_sort_key"}
                rec["alert_level"] = alvl
                rec["days_display"] = f"剩余 {dl} 天" if dl is not None else "在期有效"
                cert_records.append(rec)
            # Keep most recent 1 historical renewal for context (clearly tagged as superseded)
            for item in expired_list[:1]:
                rec = {k: v for k, v in item.items() if k != "_sort_key"}
                rec["alert_level"] = "历史换证归档"
                rec["days_display"] = "已有新证接续"
                cert_records.append(rec)
            latest = active_list[0]
            return {
                "total": len(parsed),
                "active_count": len(active_list),
                "latest_id": latest["cert_id"],
                "latest_expire": latest["expire_date"],
                "days_left": latest["days_left"],
                "status": (
                    f"临期预警（剩余 {latest['days_left']} 天，{latest['expire_date']} 到期）"
                    if (latest["days_left"] is not None and latest["days_left"] <= 90)
                    else (
                        f"半年内到期（剩余 {latest['days_left']} 天，{latest['expire_date']}）"
                        if (latest["days_left"] is not None and latest["days_left"] <= 180)
                        else f"在期有效（至 {latest['expire_date']}）"
                    )
                ),
            }

        if expired_list:
            latest = expired_list[0]
            expired_unrenewed += 1
            dl = latest["days_left"]
            overdue_txt = f"已过期 {abs(dl)} 天" if dl is not None and dl < 0 else "已过期"
            alvl = "证照已过期，未见续证"
            action = f"主体名下「{latest['cert_type']}」已于 {latest['expire_date']} 过期且公开库未见续证，须现场核验最新有效原件或实际生产子公司持证情况。"
            alerts.append({
                "cert_type": latest["cert_type"],
                "cert_id": latest["cert_id"],
                "authority": latest["authority"],
                "publish_date": latest["publish_date"],
                "expire_date": latest["expire_date"],
                "days_left": dl,
                "status": overdue_txt,
                "alert_level": alvl,
                "severity": "高关注",
                "action": action,
            })
            rec = {k: v for k, v in latest.items() if k != "_sort_key"}
            rec["alert_level"] = alvl
            rec["days_display"] = overdue_txt
            cert_records.append(rec)
            return {
                "total": len(parsed),
                "active_count": 0,
                "latest_id": latest["cert_id"],
                "latest_expire": latest["expire_date"],
                "days_left": dl,
                "status": f"已过期（{latest['expire_date']}，未见新证）",
            }

        return {
            "total": 0,
            "active_count": 0,
            "latest_id": "-",
            "latest_expire": "-",
            "days_left": None,
            "status": "未披露",
        }

    ht_info = _process_group(hitech_list or [], "高新技术企业")
    pol_info = _process_group(pollution_list or [], "排污许可证")

    # Build concise warning level & headline
    hl_parts: List[str] = []
    if ht_info["total"] > 0:
        if ht_info["active_count"] > 0 and ht_info["days_left"] is not None and ht_info["days_left"] <= 90:
            hl_parts.append(f"高企认证剩余 {ht_info['days_left']} 天到期({ht_info['latest_expire']})")
        elif ht_info["active_count"] > 0 and ht_info["days_left"] is not None and ht_info["days_left"] <= 180:
            hl_parts.append(f"高企认证 {ht_info['days_left']} 天后到期({ht_info['latest_expire']})")
        elif ht_info["active_count"] == 0:
            hl_parts.append(f"高企认证已过期({ht_info['latest_expire']})")
        else:
            hl_parts.append(f"高企在期有效(至 {ht_info['latest_expire']})")
    if pol_info["total"] > 0:
        if pol_info["active_count"] > 0 and pol_info["days_left"] is not None and pol_info["days_left"] <= 90:
            hl_parts.append(f"排污许可剩余 {pol_info['days_left']} 天到期({pol_info['latest_expire']})")
        elif pol_info["active_count"] == 0:
            hl_parts.append(f"排污许可已过期({pol_info['latest_expire']}，待核生产基地新证)")
        else:
            hl_parts.append(f"排污许可 {pol_info['active_count']} 项在期有效(至 {pol_info['latest_expire']})")

    if expiring_90d > 0 and expired_unrenewed > 0:
        warning_level = "证照临期，同时有已过期未见续证记录"
    elif expiring_90d > 0:
        warning_level = "90日内临期预警"
    elif expired_unrenewed > 0:
        warning_level = "证照已过期，未见续证"
    elif expiring_180d > 0:
        warning_level = "半年内续证提示"
    elif ht_info["active_count"] > 0 or pol_info["active_count"] > 0 or (total_certs or 0) >= 5:
        warning_level = "证照在期有效"
    else:
        warning_level = "公开证照缺口待核"
        if not hl_parts:
            hl_parts.append("母公司公开库未见高企/排污许可，须核验实际生产主体资质原件")

    return {
        "ref_date": ref.isoformat(),
        "total_certificates": total_certs,
        "certs_this_year": certs_this_year,
        "cert_types": cert_types,
        "enterprise_qual_total": eq_total,
        "enterprise_qual_highlights": eq_highlights[:6],
        "hitech_total": ht_info["total"],
        "hitech_active_count": ht_info["active_count"],
        "hitech_latest_id": ht_info["latest_id"],
        "hitech_latest_expire": ht_info["latest_expire"],
        "hitech_days_left": ht_info["days_left"],
        "hitech_status": ht_info["status"],
        "pollution_total": pol_info["total"],
        "pollution_active_count": pol_info["active_count"],
        "pollution_latest_id": pol_info["latest_id"],
        "pollution_latest_expire": pol_info["latest_expire"],
        "pollution_days_left": pol_info["days_left"],
        "pollution_status": pol_info["status"],
        "expiring_90d_count": expiring_90d,
        "expiring_180d_count": expiring_180d,
        "expired_unrenewed_count": expired_unrenewed,
        "warning_level": warning_level,
        "warning_headline": "；".join(hl_parts) if hl_parts else "公开证照状态正常",
        "alerts": alerts,
        "cert_records": cert_records,
    }


# --------------------------------------------------------------------------- #
# Single-Supplier Scorecard & Dual-Track Veto Gate
# --------------------------------------------------------------------------- #

def _sample_supplier_model(enterprise: str) -> Dict[str, Any]:
    name = f"{enterprise or '示例精密制造有限公司'}【样例演练】"
    today = dt.date.today()
    exp_45 = (today + dt.timedelta(days=45)).isoformat()
    sample_dual = {
        "cutoff_date": (today - dt.timedelta(days=365)).isoformat(),
        "months": 12,
        "verdict": "当前清洁 · 仅存历史已结记录（近12月无新增实质风险，历史风险已过窗口或已移出）",
        "admission_gate_code": "GREEN_HISTORICAL_ONLY",
        "admission_gate_label": "建议进入现场审核（12个月以前的已结记录供参考）",
        "hard_veto_count": 0,
        "yellow_light_count": 0,
        "active_redline_count": 0,
        "current_observe_count": 1,
        "current_count": 1,
        "historical_count": 2,
        "hard_veto_items": [],
        "yellow_light_items": [],
        "current_items": [
            {"category": "开庭公告（近12月/当年案号）", "count": 1, "label": "近12月一般合同开庭公告 1 条（常规复核进展，样例）", "severity": "medium", "redline_tier": "observe"},
        ],
        "historical_items": [
            {"category": "历史被执行人", "count": 1, "latest_date": "2022-05-14", "label": "12个月前历史被执行 1 条（2022-05-14，距评估日超过12个月，样例）"},
            {"category": "历史动产抵押", "count": 1, "latest_date": "2021-08-20", "label": "12个月前历史/已注销动产抵押 1 条（2021-08-20，样例）"},
        ],
        "dimensions": {
            "enforcement": {"total": 1, "current": 0, "historical": 1, "latest_current": "", "latest_historical": "2022-05-14"},
            "chattel_mortgage": {"total": 1, "current": 0, "historical": 1, "latest_current": "", "latest_historical": "2021-08-20"},
            "court_hearings": {"total": 1, "current": 1, "historical": 0},
        },
    }
    sample_cert = {
        "ref_date": today.isoformat(),
        "total_certificates": 18,
        "certs_this_year": 3,
        "cert_types": ["质量管理体系认证(ISO9001)", "汽车行业质量管理体系认证", "环境管理体系认证"],
        "enterprise_qual_total": 4,
        "enterprise_qual_highlights": ["省级·企业技术中心", "省级·专精特新中小企业"],
        "hitech_total": 2,
        "hitech_active_count": 1,
        "hitech_latest_id": "GR20234400SAMPLE",
        "hitech_latest_expire": exp_45,
        "hitech_days_left": 45,
        "hitech_status": f"临期预警（剩余 45 天，{exp_45} 到期）",
        "pollution_total": 1,
        "pollution_active_count": 1,
        "pollution_latest_id": "91440300SAMPLE001",
        "pollution_latest_expire": "2029-06-30",
        "pollution_days_left": 930,
        "pollution_status": "在期有效（至 2029-06-30）",
        "expiring_90d_count": 1,
        "expiring_180d_count": 0,
        "expired_unrenewed_count": 0,
        "warning_level": "90日内临期预警",
        "warning_headline": f"高企认证剩余 45 天到期({exp_45})；排污许可 1 项在期有效(至 2029-06-30)",
        "alerts": [
            {
                "cert_type": "高新技术企业",
                "cert_id": "GR20234400SAMPLE",
                "authority": "省级认定机构办公室（样例）",
                "publish_date": "2023-12-28",
                "expire_date": exp_45,
                "days_left": 45,
                "status": "剩余 45 天到期",
                "alert_level": "紧急临期（≤90天）",
                "severity": "高关注",
                "action": f"证书距到期仅剩 45 天（{exp_45}），准入前须核验复审公示或续证回执（样例）。",
            }
        ],
        "cert_records": [
            {"cert_type": "高新技术企业", "cert_id": "GR20234400SAMPLE", "authority": "省级认定机构办公室（样例）", "publish_date": "2023-12-28", "expire_date": exp_45, "days_left": 45, "days_display": "剩余 45 天", "raw_status": "有效", "alert_level": "紧急临期（≤90天）"},
            {"cert_type": "排污许可证", "cert_id": "91440300SAMPLE001", "authority": "市生态环境局（样例）", "publish_date": "2024-07-01", "expire_date": "2029-06-30", "days_left": 930, "days_display": "剩余 930 天", "raw_status": "有效", "alert_level": "在期有效"},
        ],
    }
    criteria = [
        {"id": "SE-01", "dimension": "司法记录与准入条件", "criterion": "核查当前失信、限高、被申请破产情况及较早的已结记录", "weight": 0.20, "fact": "当前须暂停准入事项 0 项、近12月被执行 0 条（12月前历史 1 条已结）；开庭公告 1 条（样例）", "disclosed": True, "audit_guide": "重点核对近12月未决诉讼进展，历史已结案不作否决项"},
        {"id": "SE-02", "dimension": "税务与行政合规", "criterion": "近12月行政处罚、在列经营异常及欠税排查", "weight": 0.15, "fact": "当前在列异常 0 条、近12月行政处罚 0 条、欠税 0 条（样例）", "disclosed": True, "audit_guide": "索取近一年完税证明及环保/安监/市场监管合规函"},
        {"id": "SE-03", "dimension": "主体与资本资信", "criterion": "实缴资本规模、经营年限与权威榜单", "weight": 0.10, "fact": "注册资本 3000万，实缴率 80.0%，成立 9 年（样例）", "disclosed": True, "audit_guide": "核对实缴出资证明及资产负债表所有者权益"},
        {"id": "SE-04", "dimension": "账期与财务线索", "criterion": "平台账期风险标签与有效抵质押核查", "weight": 0.10, "fact": "平台账期标签：常规；当前有效动产抵押 0 条（历史已结 1 条，样例）", "disclosed": True, "audit_guide": "平台账期标签不代替财报审计；必须核验流动比率与应收应付账期"},
        {"id": "SE-05", "dimension": "产线与产能线索", "criterion": "产线数、月产能与主要生产设备", "weight": 0.15, "fact": "产线 6 条、普工 180 人、质检 18 人（样例）", "disclosed": True, "audit_guide": "驻厂核验实际开机率、核心工序自制/外协比例及瓶颈产能"},
        {"id": "SE-06", "dimension": "品控体系与证照效期", "criterion": "ISO9001/IATF16949、高企/排污许可有效期与续证情况", "weight": 0.10, "fact": f"资质证书 18 项（ISO9001/汽车质量体系）；高企剩余 45 天到期（{exp_45}，临期预警）；排污许可有效（样例）", "disclosed": True, "audit_guide": "验看临期高企续证受理回执、认证覆盖范围及监督审报告"},
        {"id": "SE-07", "dimension": "渠道与客户稳定性", "criterion": "下游客户生态与渠道合作广度", "weight": 0.10, "fact": "公开渠道节点 14 家（与目标主体归属待验，样例）", "disclosed": True, "audit_guide": "核验前五大客户合作年限、交期达成率与单一客户依赖度"},
        {"id": "SE-08", "dimension": "用工与扩产稳定", "criterion": "在招岗位与一线技工招聘动态", "weight": 0.10, "fact": "在招岗位 12 个（仅反映平台公开招募窗口，样例）", "disclosed": True, "audit_guide": "现场确认产线人员稳定性与关键技工流失率"},
    ]
    return {
        "is_demo_sample": True,
        "subject_name": enterprise or "示例精密制造有限公司",
        "banner_note": "样例使用模拟数据。正式评估须核实企业的公开记录、证照和现场审核结果。",
        "subject_confirmed": False,
        "confirm_reason": "离线 --dry-run 演练模式（主体未实采）",
        "verdict_level": "样例建议进入现场审核，核验即将到期的证照",
        "verdict_recommendation": "人工现场审厂 + 核验临期证照续期 + 采购委员会分项评分定标",
        "verdict_summary": "分别核查当前及近12个月风险和更早的已结记录，并核对高新技术企业认定和排污许可证的有效期。采购委员会结合现场审核结果评分。",
        "methodology_note": (
            "当前存续或近12个月符合暂停条件的事项须暂缓准入。更早且已结的记录供评审参考。"
            "核查高新技术企业认定和排污许可的有效期，重点关注90日内到期及已过期且未见续证的证照。"
            "采购委员会结合现场审核、样品检测和商务报价逐项评分，确定供应商。"
        ),
        "profile": {
            "企业名称": name,
            "统一社会信用代码": "91440300SAMPLE0002",
            "法定代表人": "李某某（样例）",
            "成立日期": "2017-03-22",
            "经营状态": "存续（样例）",
            "注册资本": "3000万元人民币",
            "资本实缴率": "80.0%",
            "工厂规模": "100-499人（平台线索）",
            "账期风险标签": "常规（平台线索，非财报结论）",
        },
        "factory_clues": {
            "产线数": "6",
            "普工人数": "180",
            "质检人数": "18",
            "主要设备": "CNC加工中心、SMT贴片线、自动光学检测仪（样例）",
            "管理体系认证": "ISO9001:2015（样例）",
            "月产能": "500万件/月（平台填报线索）",
            "服务品牌数": "8",
            "主要产品数": "24",
        },
        "channel_facts": {"渠道节点数": "14", "供应商节点数": "9", "说明": "渠道关联搜索事实，与标的法定关系待核验"},
        "risk_dual_track": sample_dual,
        "cert_expiry": sample_cert,
        "veto_checks": [
            {"item": "主体身份与经营状态", "status": "样例演练", "value": "存续（样例）", "triggered": False, "tier": "hard_veto"},
            {"item": "失信被执行人（当前存续）", "status": "公开核查为 0", "value": "当前 0 条（样例）", "triggered": False, "tier": "hard_veto"},
            {"item": "限制高消费（当前/近12月）", "status": "公开核查为 0", "value": "当前 0 条（样例）", "triggered": False, "tier": "hard_veto"},
            {"item": "严重违法失信（当前在列）", "status": "公开核查为 0", "value": "当前 0 条（样例）", "triggered": False, "tier": "hard_veto"},
            {"item": "破产重整被申请（债务人）", "status": "公开核查为 0", "value": "当前 0 起（样例）", "triggered": False, "tier": "hard_veto"},
            {"item": "欠税公告（近12月）", "status": "公开核查为 0", "value": "近12月 0 条（样例）", "triggered": False, "tier": "hard_veto"},
            {"item": "经营异常（在列 vs 已移出）", "status": "公开核查为 0", "value": "当前在列 0 条 ｜ 历史已移出 0 条", "triggered": False, "tier": "yellow_light"},
            {"item": "行政处罚（近12月 vs 历史）", "status": "公开核查为 0", "value": "近12月 0 条 ｜ 12月前历史 0 条", "triggered": False, "tier": "yellow_light"},
            {"item": "被执行人（近12月 vs 历史）", "status": "近12月为 0（仅历史已结）", "value": "近12月 0 条 ｜ 12月前历史 1 条（2022-05-14，已结）", "triggered": False, "tier": "yellow_light"},
            {"item": "证照到期与续证核验", "status": "需人工核验（90日内临期预警）", "value": f"高企认证剩余 45 天到期({exp_45})；排污许可有效（样例）", "triggered": False, "tier": "cert_expiry"},
        ],
        "criteria": criteria,
        "audit_checklist": [
            {"id": "FA-01", "area": "营业资质与股权", "check": "核查营业执照、原厂/代理授权书及实缴资本证明", "evidence": "主体确认与资本实缴核验"},
            {"id": "FA-02", "area": "生产与瓶颈产能", "check": "现场抽查产线数量（线索：6条）、设备铭牌与实际班产记录", "evidence": "产线/设备台账抽盘"},
            {"id": "FA-03", "area": "证照效期与质量体系", "check": f"核验高企认证（{exp_45} 到期）续证进度、ISO原件覆盖范围及 IQC/IPQC/OQC 记录", "evidence": "临期证照续期回执与体系审核报告"},
            {"id": "FA-04", "area": "财务与账期抗压", "check": "审阅近两年财务报表、银行流水及最大授信额度", "evidence": "经审计财报与授信函"},
            {"id": "FA-05", "area": "司法记录核查", "check": "核查近12月开庭案件进展；历史已结案仅作背景留档", "evidence": "近12月涉诉台账与应急预案"},
        ],
        "risk_rows": [
            {"风险维度": "开庭公告", "记录数": 1},
            {"风险维度": "动产抵押（历史）", "记录数": 1},
            {"风险维度": "被执行人（历史）", "记录数": 1},
            {"风险维度": "行政处罚", "记录数": 0},
            {"风险维度": "经营异常", "记录数": 0},
            {"风险维度": "限制高消费", "记录数": 0},
            {"风险维度": "失信被执行人", "记录数": 0},
            {"风险维度": "欠税公告", "记录数": 0},
        ],
    }


def build_supplier_scorecard_model(payload: Mapping[str, Any], *, dry_run: bool = False) -> Dict[str, Any]:
    """Build transparent procurement supplier scorecard with Dual-Track Risk Gate & Cert Expiry Warning."""
    subj = payload.get("subject") or {}
    core = payload.get("core_analysis") or {}
    verdict = payload.get("verdict") or {}
    canon = _s(subj.get("enterprise") or subj.get("match_raw"), "目标供应商")
    subject_confirmed = bool(subj.get("resolved"))
    has_live_rows = any(
        bool(core.get(k))
        for k in (
            "se_profile", "se_factory_platform_clues", "se_channel",
            "se_risk_dims", "se_hearings", "se_restrictions", "se_penalties",
            "se_anomalies", "se_mortgages", "se_operation", "se_recruitment",
            "se_tax_arrears", "se_bankruptcy", "se_serious_violations", "se_ip_pledge",
        )
    )
    if dry_run and not subject_confirmed and not has_live_rows:
        return _sample_supplier_model(canon)

    profile = dict(core.get("se_profile") or {})
    factory_clues = dict(core.get("se_factory_platform_clues") or {})
    channel_facts = dict(core.get("se_channel") or {})
    op_facts = dict(core.get("se_operation") or {})
    rec_facts = dict(core.get("se_recruitment") or {})
    risk_rows = [dict(r) for r in (core.get("se_risk_dims") or []) if isinstance(r, Mapping)]
    dim_map = {str(r.get("风险维度") or ""): _i(r.get("记录数")) for r in risk_rows}

    risk_dual: Dict[str, Any] = dict(payload.get("risk_dual_track") or core.get("risk_dual_track") or {})
    rdims = risk_dual.get("dimensions") if isinstance(risk_dual.get("dimensions"), Mapping) else {}
    cert_exp: Dict[str, Any] = dict(payload.get("cert_expiry") or core.get("cert_expiry") or {})

    risk_queried = bool(risk_dual) or bool(risk_rows) or (subject_confirmed and not dry_run)

    op_status = _s(profile.get("经营状态"))
    stat_red = any(k in op_status for k in ("注销", "吊销", "清算", "停业"))

    # Helper for dual-track veto check row
    def _dual_hard(label: str, cur_cnt: int, hist_cnt: int, latest_hist: str = "", extra_note: str = "") -> Dict[str, Any]:
        if not risk_queried:
            return {"item": label, "status": "未披露/待查", "value": "-", "triggered": False, "tier": "hard_veto"}
        if cur_cnt > 0:
            val = f"当前/近12月 {cur_cnt} 条" + (f" ｜ 历史 {hist_cnt} 条" if hist_cnt > 0 else "") + (f"（{extra_note}）" if extra_note else "")
            return {"item": label, "status": "须暂停准入", "value": val, "triggered": True, "tier": "hard_veto"}
        if hist_cnt > 0:
            val = f"当前/近12月 0 条 ｜ 12月前历史 {hist_cnt} 条" + (f"（最新 {latest_hist}）" if latest_hist else "") + (f"；{extra_note}" if extra_note else "（已结，供参考）")
            return {"item": label, "status": "近12月为 0（仅历史已结）", "value": val, "triggered": False, "tier": "hard_veto"}
        val = "当前及历史公开核查均为 0 条" + (f"（{extra_note}）" if extra_note else "")
        return {"item": label, "status": "公开核查为 0", "value": val, "triggered": False, "tier": "hard_veto"}

    def _dual_yellow(label: str, cur_cnt: int, hist_cnt: int, latest_cur: str = "", latest_hist: str = "", cur_desc: str = "近12月新增") -> Dict[str, Any]:
        if not risk_queried:
            return {"item": label, "status": "未披露/待查", "value": "-", "triggered": False, "tier": "yellow_light"}
        if cur_cnt > 0:
            val = f"{cur_desc} {cur_cnt} 条" + (f"（最新 {latest_cur}）" if latest_cur else "") + (f" ｜ 历史已结 {hist_cnt} 条" if hist_cnt > 0 else "")
            return {"item": label, "status": "须核验整改情况", "value": val, "triggered": False, "yellow_triggered": True, "tier": "yellow_light"}
        if hist_cnt > 0:
            val = f"当前/近12月 0 条 ｜ 12月前历史已结 {hist_cnt} 条" + (f"（最新 {latest_hist}，列作历史记录）" if latest_hist else "（列作历史记录）")
            return {"item": label, "status": "近12月为 0（仅历史已结）", "value": val, "triggered": False, "tier": "yellow_light"}
        return {"item": label, "status": "公开核查为 0", "value": "当前及历史公开核查均为 0 条", "triggered": False, "tier": "yellow_light"}

    # Extract exact counts from dual_track dimensions + dim_map
    ed_cur = sum(int(x.get("count") or 0) for x in (risk_dual.get("current_items") or []) if "失信被执行" in str(x.get("category") or ""))
    lim_dim = rdims.get("consumption_restrictions") or {}
    lim_cur = int(lim_dim.get("current") or 0) + sum(int(x.get("count") or 0) for x in (risk_dual.get("current_items") or []) if x.get("category") == "限制高消费")
    lim_hist = int(lim_dim.get("historical") or 0)

    sv_dim = rdims.get("serious_violations") or {}
    sv_cur = int(sv_dim.get("current") or 0)
    sv_hist = int(sv_dim.get("historical") or 0)

    bk_dim = rdims.get("bankruptcy") or {}
    bk_resp_cur = int(bk_dim.get("as_respondent_current") or 0)
    bk_resp_hist = int(bk_dim.get("as_respondent_historical") or 0)
    bk_app_tot = int(bk_dim.get("as_applicant_current") or 0) + int(bk_dim.get("as_applicant_historical") or 0)
    bk_note = f"另作为债权申请人对下游债务人提起破产 {bk_app_tot} 起，非自身破产" if bk_app_tot > 0 else ""

    tx_dim = rdims.get("tax_arrears") or {}
    tx_cur = int(tx_dim.get("current") or 0)
    tx_hist = int(tx_dim.get("historical") or 0)

    anom_dim = rdims.get("anomalies") or {}
    anom_cur = int(anom_dim.get("current") or 0)
    anom_hist = int(anom_dim.get("historical") or 0)

    pen_dim = rdims.get("penalties") or {}
    pen_cur = int(pen_dim.get("current") or 0)
    pen_hist = int(pen_dim.get("historical") or 0)

    enf_dim = rdims.get("enforcement") or {}
    enf_cur = int(enf_dim.get("current") or 0)
    enf_hist = int(enf_dim.get("historical") or 0)

    hr_dim = rdims.get("court_hearings") or {}
    hr_tot = int(hr_dim.get("total") or dim_map.get("开庭公告") or 0)
    hr_cur = int(hr_dim.get("current") or 0)
    hr_hist = int(hr_dim.get("historical") or 0)

    mt_dim = rdims.get("chattel_mortgage") or {}
    mt_cur = int(mt_dim.get("current") or 0)
    mt_hist = int(mt_dim.get("historical") or 0)

    veto_checks: List[Dict[str, Any]] = [
        {
            "item": "主体身份与经营状态",
            "status": "须暂停准入" if (stat_red or not subject_confirmed) else "已确认",
            "value": f"主体确认={subject_confirmed} ｜ 经营状态={op_status}",
            "triggered": bool(stat_red or not subject_confirmed),
            "tier": "hard_veto",
        },
        _dual_hard("失信被执行人（当前存续）", ed_cur, 0),
        _dual_hard("限制高消费（当前/近12月）", lim_cur, lim_hist, str(lim_dim.get("latest_historical") or "")),
        _dual_hard("严重违法失信（当前在列）", sv_cur, sv_hist),
        _dual_hard("破产重整被申请（债务人）", bk_resp_cur, bk_resp_hist, str(bk_dim.get("latest_historical") or ""), extra_note=bk_note),
        _dual_hard("欠税公告（近12月）", tx_cur, tx_hist),
        _dual_yellow("经营异常（当前在列 vs 已移出）", anom_cur, anom_hist, cur_desc="当前在列/近12月"),
        _dual_yellow("行政处罚（近12月 vs 历史）", pen_cur, pen_hist, str(pen_dim.get("latest_current") or ""), str(pen_dim.get("latest_historical") or "")),
        _dual_yellow("被执行人（近12月 vs 历史）", enf_cur, enf_hist, str(enf_dim.get("latest_current") or ""), str(enf_dim.get("latest_historical") or "")),
        {
            "item": "开庭公告（近12月 vs 历史）",
            "status": "常规复核" if hr_tot > 0 else ("公开核查为 0" if risk_queried else "未披露/待查"),
            "value": (
                f"近12月/当年案号 {hr_cur} 条 ｜ 历史年份 {hr_hist} 条（累计披露 {hr_tot} 条，常规商事诉讼需核实对供货的影响，暂不据此排除供应商）"
                if hr_tot > 0 else "公开核查为 0 条"
            ),
            "triggered": False,
            "tier": "observe",
        },
    ]

    if cert_exp:
        cw_lvl = str(cert_exp.get("warning_level") or "证照在期有效")
        cw_hl = str(cert_exp.get("warning_headline") or "-")
        has_cert_warn = bool(cert_exp.get("expiring_90d_count") or cert_exp.get("expired_unrenewed_count"))
        veto_checks.append({
            "item": "证照到期与续证核验",
            "status": f"需核验（{cw_lvl}）" if (has_cert_warn or cw_lvl != "证照在期有效") else "在期有效",
            "value": cw_hl,
            "triggered": False,
            "yellow_triggered": has_cert_warn,
            "tier": "cert_expiry",
        })

    # Criteria SE-01..SE-08
    cert_total_str = str(cert_exp.get("total_certificates")) if cert_exp.get("total_certificates") is not None else "-"
    cert_types_top = "、".join((cert_exp.get("cert_types") or [])[:4]) or _s(factory_clues.get("管理体系认证"))
    eq_cnt = cert_exp.get("enterprise_qual_total")
    cert_fact_parts = [f"认证总览 {cert_total_str} 项"]
    if cert_types_top != "-":
        cert_fact_parts.append(f"体系:{cert_types_top}")
    if eq_cnt:
        cert_fact_parts.append(f"企业资质 {eq_cnt} 项")
    if cert_exp.get("warning_headline"):
        cert_fact_parts.append(f"效期:{cert_exp['warning_headline']}")

    rk_cnt = len(core.get("se_rankings") or [])
    rk_top = ""
    if core.get("se_rankings"):
        first_rk = core["se_rankings"][0]
        rk_top = f"｜上榜 {op_facts.get('上榜记录', rk_cnt)} 项（如 {first_rk.get('榜单名称', '-')} 第{first_rk.get('排名', '-')}位）"

    criteria = [
        {
            "id": "SE-01", "dimension": "司法记录与准入条件", "criterion": "核查当前失信、限高、被申请破产情况及较早的已结记录", "weight": 0.20,
            "fact": f"当前须暂停准入事项 {risk_dual.get('hard_veto_count', 0)} 项 ｜ 近12月被执行 {enf_cur} 条（历史 {enf_hist} 条） ｜ 近12月/当年开庭 {hr_cur} 条（累计 {hr_tot} 条）",
            "disclosed": risk_queried,
            "audit_guide": "优先核对近12月未决大额涉诉是否影响履约或账户查封；12月前历史已结案仅作背景留档",
        },
        {
            "id": "SE-02", "dimension": "税务与行政合规", "criterion": "近12月行政处罚、在列经营异常及欠税公告排查", "weight": 0.15,
            "fact": f"近12月处罚 {pen_cur} 条（历史 {pen_hist}） / 在列异常 {anom_cur} 条（历史已移出 {anom_hist}） / 近12月欠税 {tx_cur} 条",
            "disclosed": risk_queried,
            "audit_guide": "索取税务局无欠税证明及近12月环保/安监/市场监管合规函",
        },
        {
            "id": "SE-03", "dimension": "主体与资本资信", "criterion": "注册资本、实缴率、存续年限与权威榜单", "weight": 0.10,
            "fact": f"注册资本 {_s(profile.get('注册资本'))} / 实缴率 {_s(profile.get('资本实缴率'))} / 成立 {_s(profile.get('成立日期'))}{rk_top}",
            "disclosed": any(_s(profile.get(k)) != "-" for k in ("注册资本", "资本实缴率", "成立日期")),
            "audit_guide": "核查出资实缴回单、上市公司财报或控股股东连带担保能力",
        },
        {
            "id": "SE-04", "dimension": "账期与资产受限", "criterion": "平台账期标签、有效动产抵押与经营规模", "weight": 0.10,
            "fact": f"账期标签 {_s(profile.get('账期风险') or factory_clues.get('账期风险'))} / 有效动产抵押 {mt_cur} 笔（历史 {mt_hist} 笔） / 规模 {_s(op_facts.get('人员规模'))}",
            "disclosed": bool(risk_queried or op_facts),
            "audit_guide": "账期标签不代替财报审计；须查验现金流及当前有效抵质押余额（历史已注销抵押不构成本期风险）",
        },
        {
            "id": "SE-05", "dimension": "产线与产能线索", "criterion": "产线数量、月产能与生产设备（需现场核）", "weight": 0.15,
            "fact": f"产线 {_s(factory_clues.get('产线数'))} / 主要产品 {_s(factory_clues.get('主要产品数'))} / 月产能 {_s(factory_clues.get('月产能'))} / 工厂规模 {_s(profile.get('工厂规模标签') or profile.get('工厂规模'))}",
            "disclosed": any(_s(factory_clues.get(k)) != "-" for k in ("产线数", "主要产品数", "月产能", "主要设备")),
            "audit_guide": "现场核验实际供货生产基地的产线真实性、稼动率及高峰期交期冗余",
        },
        {
            "id": "SE-06", "dimension": "品控体系与证照效期", "criterion": "管理体系认证、高企/排污许可有效期与续证情况", "weight": 0.10,
            "fact": " ｜ ".join(cert_fact_parts),
            "disclosed": bool(cert_exp.get("total_certificates") or cert_exp.get("hitech_total") or factory_clues.get("管理体系认证")),
            "audit_guide": "重点核验临期高企续证受理回执、已过期排污许可新证或生产基地子公司持证原件，核对 ISO/IATF 覆盖料号",
        },
        {
            "id": "SE-07", "dimension": "渠道与客户生态", "criterion": "下游客户生态、招投标履历与渠道广度", "weight": 0.10,
            "fact": "｜".join(f"{k}:{v}" for k, v in list(channel_facts.items())[:3]) or "未披露渠道统计",
            "disclosed": bool(channel_facts),
            "audit_guide": "抽访标杆客户交付口碑，核实前五大客户/供应商断供预案",
        },
        {
            "id": "SE-08", "dimension": "用工与履约稳定", "criterion": "普工配置及平台在招动态", "weight": 0.10,
            "fact": f"普工 {_s(factory_clues.get('普工人数'))} / 在招岗位 {_s(rec_facts.get('当前在招'))}",
            "disclosed": bool(factory_clues.get("普工人数") or rec_facts),
            "audit_guide": "核实核心技工稳定率及旺季用工弹性",
        },
    ]

    cert_audit_ev = cert_exp.get("warning_headline") or _s(factory_clues.get("管理体系认证"))
    audit_checklist = [
        {"id": "FA-01", "area": "资质与合规", "check": "核对营业执照、行业生产许可及无当前失信/限高/欠税证明", "evidence": _s(profile.get("统一社会信用代码"))},
        {"id": "FA-02", "area": "产线与设备", "check": "现场查验实际生产基地地址、产线开工及核心设备权属", "evidence": _s(factory_clues.get("主要设备") or profile.get("工厂地址"))},
        {"id": "FA-03", "area": "证照有效期与续证核验", "check": "逐项验看高企复审/续证进度、排污许可新证（含生产基地子公司持证）及 ISO/IATF 监督审核报告", "evidence": cert_audit_ev},
        {"id": "FA-04", "area": "账期与财务", "check": "获取经审计财报，评估赊销账期违约风险与当前有效资产抵质押", "evidence": f"当前有效动产抵押 {mt_cur} 笔（历史 {mt_hist} 笔）"},
        {"id": "FA-05", "area": "司法记录核查", "check": "重点核查近12个月新增的重大诉讼和执行进展。更早且已结的案件供评审参考。", "evidence": f"当前及近12个月影响准入的事项 {risk_dual.get('active_redline_count', 0)} 项 ｜ 近12月/当年开庭 {hr_cur} 条（历史 {hr_hist} 条）"},
    ]

    return {
        "is_demo_sample": False,
        "subject_name": canon,
        "banner_note": f"供应商准入打分卡与核验台账生成时间：{dt.datetime.now().strftime('%Y-%m-%d %H:%M')}；依据公开记录核查准入风险和证照有效期。采购委员会结合现场审核结果评分。",
        "subject_confirmed": subject_confirmed,
        "confirm_reason": _s(subj.get("resolve_reason")),
        "verdict_level": _s(verdict.get("level"), "建议进入现场审核"),
        "verdict_recommendation": _s(verdict.get("recommendation"), "推进驻厂审核与样品验证"),
        "verdict_summary": _s(verdict.get("summary")),
        "methodology_note": (
            "分别核查当前及近12个月事项（失信、限高、在列异常、近期处罚或被执行、欠税、被申请破产）和更早且已结的记录。"
            "核对高新技术企业认定和排污许可的有效期，重点关注90日内到期及已过期且未见续证的证照。"
            "采购委员会结合现场审核、样品检测和商务报价逐项评分，确定供应商。"
        ),
        "profile": profile or {"企业名称": canon},
        "factory_clues": factory_clues,
        "channel_facts": channel_facts,
        "risk_dual_track": risk_dual,
        "cert_expiry": cert_exp,
        "veto_checks": veto_checks,
        "criteria": criteria,
        "audit_checklist": audit_checklist,
        "risk_rows": risk_rows,
        "peer_comparison": list(core.get("peer_comparison") or []),
    }


# --------------------------------------------------------------------------- #
# Multi-Candidate Peer Comparison (Dual-Track Risk + Cert Expiry + Full Signals)
# --------------------------------------------------------------------------- #

def parse_capital_wan(val: Any) -> Optional[float]:
    """Parse registered capital representations into RMB 万元 (10k CNY)."""
    if val in (None, "", "-", "—"):
        return None
    if isinstance(val, Mapping):
        raw_v = val.get("value")
        unit = str(val.get("unit") or "").strip()
        try:
            fv = float(str(raw_v).replace(",", ""))
        except (TypeError, ValueError):
            return None
        if "亿" in unit:
            return fv * 10000.0
        if "万" in unit:
            return fv
        return fv / 10000.0 if fv >= 100000.0 else fv
    txt = str(val).replace(",", "").strip()
    m = re.search(r"(\d+(?:\.\d+)?)", txt)
    if not m:
        return None
    fv = float(m.group(1))
    if "亿" in txt:
        return fv * 10000.0
    if "万" in txt:
        return fv
    return fv / 10000.0 if fv >= 100000.0 else fv


def _calc_tenure_years(est_date: str) -> Optional[int]:
    m = re.search(r"(19|20)\d{2}", str(est_date or ""))
    if not m:
        return None
    yr = int(m.group(0))
    now_yr = dt.datetime.now().year
    return max(0, now_yr - yr)


def compute_supplier_benchmark_entry(raw: Mapping[str, Any]) -> Dict[str, Any]:
    """Evaluate ANY supplier candidate (primary or peer) on the EXACT SAME Dual-Track Risk + Cert Expiry + 6-Dim Rubric."""
    name = _s(raw.get("name"), "候选供应商")
    is_primary = bool(raw.get("is_primary"))
    dry_run = bool(raw.get("dry_run"))

    op_status = _s(raw.get("operating_status"), "-")
    reg_cap = _s(raw.get("registered_capital"), "-")
    cap_wan = parse_capital_wan(raw.get("capital_wan") if raw.get("capital_wan") is not None else reg_cap)
    est_date = _s(raw.get("establish_date"), "-")
    tenure = _calc_tenure_years(est_date)

    dual = raw.get("risk_dual_track") if isinstance(raw.get("risk_dual_track"), Mapping) else {}
    rdims = dual.get("dimensions") if isinstance(dual.get("dimensions"), Mapping) else {}
    cert_exp = raw.get("cert_expiry") if isinstance(raw.get("cert_expiry"), Mapping) else {}

    # Totals
    hearings = max(0, _i(raw.get("hearings_count")) or 0)
    judgments = max(0, _i(raw.get("judgments_count")) or 0)
    enforcement_tot = max(0, _i(raw.get("enforcement_count")) or 0)
    dishonest = max(0, _i(raw.get("dishonest_count")) or 0)
    restrictions_tot = max(0, _i(raw.get("restriction_count")) or 0)
    penalties_tot = max(0, _i(raw.get("penalties_count")) or 0)
    anomalies_tot = max(0, _i(raw.get("anomalies_count")) or 0)
    serious_tot = max(0, _i(raw.get("serious_violation_count")) or 0)
    bankruptcy_tot = max(0, _i(raw.get("bankruptcy_count")) or 0)
    tax_tot = max(0, _i(raw.get("tax_arrear_count")) or 0)
    mortgages_tot = max(0, _i(raw.get("mortgages_count")) or 0)

    # Dual-Track Current vs Historical split (prefer dual_track dimensions!)
    if dual:
        enf_cur = int((rdims.get("enforcement") or {}).get("current") or 0)
        enf_hist = int((rdims.get("enforcement") or {}).get("historical") or 0)
        pen_cur = int((rdims.get("penalties") or {}).get("current") or 0)
        pen_hist = int((rdims.get("penalties") or {}).get("historical") or 0)
        anom_cur = int((rdims.get("anomalies") or {}).get("current") or 0)
        anom_hist = int((rdims.get("anomalies") or {}).get("historical") or 0)
        sv_cur = int((rdims.get("serious_violations") or {}).get("current") or 0)
        tx_cur = int((rdims.get("tax_arrears") or {}).get("current") or 0)
        bk_resp_cur = int((rdims.get("bankruptcy") or {}).get("as_respondent_current") or 0)
        bk_resp_hist = int((rdims.get("bankruptcy") or {}).get("as_respondent_historical") or 0)
        bk_app_cur = int((rdims.get("bankruptcy") or {}).get("as_applicant_current") or 0)
        bk_app_hist = int((rdims.get("bankruptcy") or {}).get("as_applicant_historical") or 0)
        lim_cur = int((rdims.get("consumption_restrictions") or {}).get("current") or 0) + sum(
            int(x.get("count") or 0) for x in (dual.get("current_items") or []) if x.get("category") == "限制高消费"
        )
        lim_hist = int((rdims.get("consumption_restrictions") or {}).get("historical") or 0)
        mt_cur = int((rdims.get("chattel_mortgage") or {}).get("current") or 0)
        mt_hist = int((rdims.get("chattel_mortgage") or {}).get("historical") or 0)
        hr_cur = int((rdims.get("court_hearings") or {}).get("current") or 0)
        hr_hist = int((rdims.get("court_hearings") or {}).get("historical") or 0)
    else:
        enf_cur, enf_hist = enforcement_tot, 0
        pen_cur, pen_hist = penalties_tot, 0
        anom_cur, anom_hist = anomalies_tot, 0
        sv_cur = serious_tot
        tx_cur = tax_tot
        bk_resp_cur, bk_resp_hist, bk_app_cur, bk_app_hist = bankruptcy_tot, 0, 0, 0
        lim_cur, lim_hist = restrictions_tot, 0
        mt_cur, mt_hist = mortgages_tot, 0
        hr_cur, hr_hist = hearings, 0

    hitech_cnt = max(0, _i(raw.get("hitech_count")) or 0)
    hitech_active = int(cert_exp.get("hitech_active_count") or 0) if cert_exp else hitech_cnt
    cert_total_i = _i(cert_exp.get("total_certificates")) if cert_exp.get("total_certificates") is not None else _i(raw.get("cert_total"))
    eq_total_i = _i(cert_exp.get("enterprise_qual_total")) if cert_exp else (_i(raw.get("enterprise_qual_total")) or 0)
    pol_active = int(cert_exp.get("pollution_active_count") or 0) if cert_exp else 0
    exp_90d = int(cert_exp.get("expiring_90d_count") or 0) if cert_exp else 0
    exp_unrenewed = int(cert_exp.get("expired_unrenewed_count") or 0) if cert_exp else 0
    iso_cert = _s(raw.get("iso_cert"), "-")
    if iso_cert == "-" and cert_exp.get("cert_types"):
        iso_cert = "、".join((cert_exp.get("cert_types") or [])[:3])

    factory_lines = _s(raw.get("factory_lines"), "-")
    factory_products = _i(raw.get("factory_products")) or 0
    factory_workers = _s(raw.get("factory_workers"), "-")
    factory_scale = _s(raw.get("factory_scale"), "-")
    factory_equip = _s(raw.get("factory_equipment"), "-")
    monthly_prod = _s(raw.get("monthly_production"), "-")
    channel_nodes = max(0, _i(raw.get("channel_nodes")) or 0)
    customers_cnt = max(0, _i(raw.get("customers_count")) or 0)
    bidding_cnt = max(0, _i(raw.get("bidding_count")) or 0)
    rec_jobs = max(0, _i(raw.get("recruitment_jobs")) or 0)
    rankings_tot = max(0, _i(raw.get("rankings_total")) or 0)
    top_ranking = _s(raw.get("top_ranking"), "-")

    # --- 1. Dual-Track Redline Veto Gate (Current/12m Active vs Historical Resolved!) ---
    veto_reasons: List[str] = []
    if any(k in op_status for k in ("注销", "吊销", "清算", "停业")):
        veto_reasons.append(f"异常存续({op_status})")
    if dishonest > 0:
        veto_reasons.append(f"当前失信({dishonest})")
    if lim_cur > 0:
        veto_reasons.append(f"当前/近12月限高({lim_cur})")
    if sv_cur > 0:
        veto_reasons.append(f"当前在列严重违法({sv_cur})")
    if bk_resp_cur > 0:
        veto_reasons.append(f"近12月自身破产被申请({bk_resp_cur})")
    if tx_cur > 0:
        veto_reasons.append(f"近12月欠税({tx_cur})")
    veto_triggered = bool(veto_reasons)

    yellow_reasons: List[str] = []
    if anom_cur > 0:
        yellow_reasons.append(f"当前在列/近12月异常({anom_cur})")
    if pen_cur > 0:
        yellow_reasons.append(f"近12月处罚({pen_cur})")
    if enf_cur > 0:
        yellow_reasons.append(f"近12月被执行({enf_cur})")
    yellow_triggered = (not veto_triggered) and bool(yellow_reasons)

    # Historical background notes (NEVER cause veto!)
    hist_notes: List[str] = []
    if enf_hist > 0:
        lh = (rdims.get("enforcement") or {}).get("latest_historical") or ""
        hist_notes.append(f"历史被执行 {enf_hist} 条" + (f"({lh[:4]})" if lh else ""))
    if pen_hist > 0:
        hist_notes.append(f"历史处罚 {pen_hist} 条")
    if anom_hist > 0:
        hist_notes.append(f"历史已移出异常 {anom_hist} 条")
    if mt_hist > 0:
        hist_notes.append(f"历史动产抵押 {mt_hist} 笔")
    if bk_app_hist > 0:
        hist_notes.append(f"历史债权破产申请 {bk_app_hist} 起(非自身破产)")
    if hr_hist > 0:
        hist_notes.append(f"历史开庭 {hr_hist} 条")

    # --- 2. Identical 6-Dimension Weighted Rubric (0–100 each) ---
    # D1: 司法信用与双轨合规 (30%) — Active Redlines heavily penalized, Historical Resolved light background only
    s1 = 100.0
    if veto_triggered:
        s1 -= 60.0
    if enf_cur > 0:
        s1 -= min(22.0, 10.0 + enf_cur * 3.0)
    if pen_cur > 0:
        s1 -= min(18.0, pen_cur * 7.0)
    if anom_cur > 0:
        s1 -= min(18.0, anom_cur * 9.0)
    # Current/recent-12m general hearings (capped modestly for large manufacturers)
    if hr_cur >= 60:
        s1 -= 12.0
    elif hr_cur >= 20:
        s1 -= 9.0
    elif hr_cur >= 5:
        s1 -= 6.0
    elif hr_cur > 0:
        s1 -= 3.0
    # Historical resolved records: very gentle background weight (max -4 total, never mis-penalize!)
    hist_bg_penalty = 0.0
    if enf_hist > 0:
        hist_bg_penalty += min(2.0, enf_hist * 1.0)
    if pen_hist > 0 or anom_hist > 0:
        hist_bg_penalty += min(2.0, (pen_hist + anom_hist) * 0.8)
    s1 -= min(4.0, hist_bg_penalty)
    s1 = max(0.0, min(100.0, round(s1, 1)))

    # D2: 主体资信与权威背书 (15%)
    if cap_wan is None:
        s2 = 55.0
    elif cap_wan >= 100000.0:
        s2 = 92.0
    elif cap_wan >= 10000.0:
        s2 = 85.0
    elif cap_wan >= 3000.0:
        s2 = 76.0
    elif cap_wan >= 1000.0:
        s2 = 66.0
    else:
        s2 = 56.0
    if tenure is not None:
        if tenure >= 10:
            s2 += 4.0
        elif tenure >= 5:
            s2 += 2.0
    if rankings_tot >= 10 or "世界500强" in top_ranking:
        s2 += 4.0
    elif rankings_tot >= 1:
        s2 += 2.0
    s2 = max(0.0, min(100.0, round(s2, 1)))

    # D3: 高新资质与证照效期 (20%)
    s3 = 25.0
    if hitech_active >= 1:
        s3 += 25.0
    elif hitech_cnt >= 1:
        s3 += 10.0
    if cert_total_i is not None:
        if cert_total_i >= 100:
            s3 += 25.0
        elif cert_total_i >= 20:
            s3 += 19.0
        elif cert_total_i >= 5:
            s3 += 12.0
        elif cert_total_i >= 1:
            s3 += 6.0
    if (eq_total_i or 0) >= 15:
        s3 += 12.0
    elif (eq_total_i or 0) >= 1:
        s3 += 7.0
    if iso_cert != "-":
        s3 += 12.0
    if pol_active >= 1:
        s3 += 5.0
    # Modest cert-expiry risk deduction so断证/临期 visibly differentiates candidates
    if exp_unrenewed > 0:
        s3 -= 5.0
    if exp_90d > 0:
        s3 -= 2.0
    s3 = max(0.0, min(100.0, round(s3, 1)))

    # D4: 产线产能与工厂信号 (15%)
    s4 = 40.0
    if factory_lines != "-":
        s4 += 22.0
    if factory_products >= 100:
        s4 += 20.0
    elif factory_products >= 20:
        s4 += 14.0
    elif factory_products > 0 or factory_equip != "-":
        s4 += 8.0
    if factory_workers != "-" or factory_scale in ("大型", "中型") or monthly_prod != "-":
        s4 += 16.0
    s4 = max(0.0, min(100.0, round(s4, 1)))

    # D5: 渠道生态与招投标履历 (10%)
    s5 = 40.0
    if bidding_cnt >= 10:
        s5 += 32.0
    elif bidding_cnt >= 3:
        s5 += 22.0
    elif bidding_cnt >= 1:
        s5 += 12.0
    if customers_cnt >= 3 or channel_nodes >= 10:
        s5 += 28.0
    elif customers_cnt >= 1 or channel_nodes >= 1:
        s5 += 16.0
    s5 = max(0.0, min(100.0, round(s5, 1)))

    # D6: 资产稳健与用工活力 (10%) — only CURRENT active mortgages deduct!
    s6 = 74.0
    if mt_cur > 0:
        s6 -= min(25.0, mt_cur * 8.0)
    if rec_jobs >= 20:
        s6 += 18.0
    elif rec_jobs >= 5:
        s6 += 13.0
    elif rec_jobs >= 1:
        s6 += 7.0
    if rankings_tot >= 5:
        s6 += 6.0
    s6 = max(25.0, min(100.0, round(s6, 1)))

    sub_scores = {
        "compliance_credit": s1,
        "capital_tenure": s2,
        "qualification": s3,
        "factory_capacity": s4,
        "channel_bidding": s5,
        "stability": s6,
    }
    weighted_score = round(sum(sub_scores[k] * w for k, _, w in PEER_RUBRIC_WEIGHTS), 1)

    if veto_triggered:
        dual_gate = "须暂停准入"
        veto_status = f"暂停准入（{'、'.join(veto_reasons[:3])}）"
        recommendation = "暂缓准入并由法务核查"
    elif yellow_triggered:
        dual_gate = "附条件考察"
        veto_status = f"附条件考察（{'、'.join(yellow_reasons[:3])}）"
        recommendation = "核验整改情况后考察"
    elif hist_notes:
        dual_gate = "建议进入现场审核"
        veto_status = "未见须暂停准入的事项，已结记录供参考"
        recommendation = "优先入围候选" if weighted_score >= 78.0 else ("常规复核候选" if weighted_score >= 65.0 else "审慎考察候选")
    else:
        dual_gate = "建议进入现场审核"
        veto_status = "已查询的公开记录中未见须暂停准入或附条件考察的事项"
        recommendation = "优先入围候选" if weighted_score >= 78.0 else ("常规复核候选" if weighted_score >= 65.0 else "审慎考察候选")

    cert_parts: List[str] = []
    if cert_total_i is not None:
        cert_parts.append(f"证书 {cert_total_i} 项")
    cert_parts.append(f"高新有效 {hitech_active}/{hitech_cnt}")
    if eq_total_i:
        cert_parts.append(f"企业资质 {eq_total_i} 项")
    hitech_cert_display = " / ".join(cert_parts)

    cert_expiry_level = str(cert_exp.get("warning_level") or "证照在期有效") if cert_exp else ("在期有效" if hitech_active else "待核验")
    cert_expiry_display = str(cert_exp.get("warning_headline") or hitech_cert_display) if cert_exp else hitech_cert_display

    cur_risk_parts: List[str] = []
    if veto_reasons:
        cur_risk_parts.append(f"须暂停准入的事项：{'、'.join(veto_reasons)}")
    elif yellow_reasons:
        cur_risk_parts.append(f"待核验事项：{'、'.join(yellow_reasons)}")
    else:
        cur_risk_parts.append("近期影响准入的事项 0 项")
    cur_risk_parts.append(f"近12月/当年开庭 {hr_cur}")
    if bk_app_cur > 0:
        cur_risk_parts.append(f"债权破产申请 {bk_app_cur}(非自身)")
    current_risk_display = " ｜ ".join(cur_risk_parts)
    historical_risk_display = "、".join(hist_notes[:4]) if hist_notes else "公开记录中未见重大历史风险"

    lit_parts = [f"开庭 {hearings}(近期 {hr_cur})"]
    if judgments > 0:
        lit_parts.append(f"裁判 {judgments}")
    lit_parts.append(f"被执行 近0/史{enf_hist}" if (enf_cur == 0 and enf_hist > 0) else f"被执行 {enforcement_tot}")
    lit_parts.append(f"失信 {dishonest} / 限高 {lim_cur}")
    litigation_display = " / ".join(lit_parts)
    litigation_count = hearings + enforcement_tot + dishonest + restrictions_tot

    fc_parts: List[str] = []
    if factory_lines != "-":
        fc_parts.append(f"产线 {factory_lines}")
    if factory_products > 0:
        fc_parts.append(f"主要产品 {factory_products} 项")
    if factory_scale != "-" and factory_scale not in str(factory_workers):
        fc_parts.append(f"规模 {factory_scale}")
    elif factory_workers != "-":
        fc_parts.append(f"用工 {factory_workers}")
    if monthly_prod != "-":
        fc_parts.append(f"月产 {monthly_prod}")
    if bidding_cnt > 0:
        fc_parts.append(f"标讯 {bidding_cnt} 条")
    if customers_cnt > 0:
        fc_parts.append(f"客户 {customers_cnt} 家")
    elif channel_nodes > 0:
        fc_parts.append(f"渠道 {channel_nodes} 家")
    factory_channel_display = " ｜ ".join(fc_parts) if fc_parts else "公开工厂/渠道信号有限（待驻厂核验）"

    rankings_display = (
        f"上榜 {rankings_tot} 项（{top_ranking}）"
        if (rankings_tot > 0 and top_ranking != "-")
        else (f"上榜 {rankings_tot} 项" if rankings_tot > 0 else "未披露权威榜单")
    )

    return {
        "name": name,
        "role": "主评估主体" if is_primary else "候选对比商",
        "is_primary": is_primary,
        "weighted_score": weighted_score,
        "weighted_score_display": f"{weighted_score:.1f} 分（基准参考）",
        "veto_triggered": veto_triggered,
        "yellow_triggered": yellow_triggered,
        "dual_track_gate": dual_gate,
        "veto_status": veto_status,
        "veto_reasons": "、".join(veto_reasons) if veto_reasons else "无",
        "yellow_reasons": "、".join(yellow_reasons) if yellow_reasons else "无",
        "current_risk_display": current_risk_display,
        "historical_risk_display": historical_risk_display,
        "registered_capital": reg_cap,
        "capital_wan": cap_wan,
        "operating_status": op_status,
        "establish_date": est_date,
        "rankings_total": rankings_tot,
        "rankings_display": rankings_display,
        "hitech_count": hitech_cnt,
        "hitech_active_count": hitech_active,
        "cert_total_display": str(cert_total_i) if cert_total_i is not None else "-",
        "enterprise_qual_total": eq_total_i or 0,
        "hitech_cert_display": hitech_cert_display,
        "cert_expiry_level": cert_expiry_level,
        "cert_expiry_display": cert_expiry_display,
        "expiring_90d_count": exp_90d,
        "expired_unrenewed_count": exp_unrenewed,
        "litigation_count": litigation_count,
        "hearings_count": hearings,
        "hearings_current": hr_cur,
        "enforcement_count": enforcement_tot,
        "enforcement_current": enf_cur,
        "enforcement_historical": enf_hist,
        "dishonest_count": dishonest,
        "restriction_count": restrictions_tot,
        "litigation_display": litigation_display,
        "factory_channel_display": factory_channel_display,
        "sub_scores": sub_scores,
        "recommendation": recommendation,
        "risk_dual_track": dict(dual) if dual else {},
        "cert_expiry": dict(cert_exp) if cert_exp else {},
        "dry_run": dry_run,
    }


def extract_primary_benchmark_raw(
    model: Mapping[str, Any],
    forensics: Mapping[str, Any],
    payload: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Extract comparable public metrics (including Dual-Track Risk & Cert Expiry) for the primary supplier."""
    profile = model.get("profile") or {}
    factory = model.get("factory_clues") or {}
    channel = model.get("channel_facts") or {}
    risk_map = {
        str(r.get("风险维度") or ""): (_i(r.get("记录数")) or 0)
        for r in (model.get("risk_rows") or [])
        if isinstance(r, Mapping)
    }
    qual = forensics.get("qual_summary") or {}
    bid = forensics.get("bidding_summary") or {}
    core = (payload or {}).get("core_analysis") or {}
    rec = core.get("se_recruitment") or {}
    op = core.get("se_operation") or {}
    rankings = list(core.get("se_rankings") or [])
    risk_dual = (payload or {}).get("risk_dual_track") or model.get("risk_dual_track") or core.get("risk_dual_track") or {}
    cert_exp = (payload or {}).get("cert_expiry") or model.get("cert_expiry") or core.get("cert_expiry") or {}
    rdims = risk_dual.get("dimensions") if isinstance(risk_dual.get("dimensions"), Mapping) else {}

    top_custs = [
        c.strip()
        for c in str(qual.get("top_customers") or "").split("、")
        if c.strip() and c.strip() != "-"
    ]
    chan_nodes = 0
    for k, v in channel.items():
        if "节点" in str(k) or "总数" in str(k) or "返回数" in str(k):
            iv = _i(v)
            if iv:
                chan_nodes = max(chan_nodes, iv)

    top_rank_str = "-"
    if rankings:
        r0 = rankings[0]
        rname = _s(r0.get("榜单名称") or r0.get("rankingListName"), "")
        rpos = _s(r0.get("排名") or r0.get("rank"), "")
        if rname:
            top_rank_str = f"{rname} #{rpos}" if (rpos and rpos != "-") else rname

    return {
        "name": _s(model.get("subject_name"), "主评估供应商"),
        "is_primary": True,
        "dry_run": bool(model.get("is_demo_sample")),
        "operating_status": _s(profile.get("经营状态"), "-"),
        "registered_capital": _s(profile.get("注册资本"), "-"),
        "establish_date": _s(profile.get("成立日期"), "-"),
        "hitech_count": _i(cert_exp.get("hitech_total")) if cert_exp.get("hitech_total") is not None else (_i(qual.get("hitech_count")) or 0),
        "cert_total": _i(cert_exp.get("total_certificates")) if cert_exp.get("total_certificates") is not None else _i(qual.get("cert_total")),
        "enterprise_qual_total": _i(cert_exp.get("enterprise_qual_total")) or 0,
        "iso_cert": _s(factory.get("管理体系认证"), "-"),
        "hearings_count": int((rdims.get("court_hearings") or {}).get("total") or risk_map.get("开庭公告") or 0),
        "judgments_count": int((rdims.get("judgments") or {}).get("total") or risk_map.get("裁判文书") or 0),
        "enforcement_count": int((rdims.get("enforcement") or {}).get("total") or risk_map.get("被执行人") or 0),
        "dishonest_count": risk_map.get("失信被执行人", 0),
        "restriction_count": int((rdims.get("consumption_restrictions") or {}).get("total") or risk_map.get("限制高消费") or 0),
        "penalties_count": int((rdims.get("penalties") or {}).get("total") or risk_map.get("行政处罚") or 0),
        "anomalies_count": int((rdims.get("anomalies") or {}).get("total") or risk_map.get("经营异常") or 0),
        "serious_violation_count": int((rdims.get("serious_violations") or {}).get("total") or risk_map.get("严重违法") or 0),
        "bankruptcy_count": int((rdims.get("bankruptcy") or {}).get("total") or risk_map.get("破产重整") or 0),
        "tax_arrear_count": int((rdims.get("tax_arrears") or {}).get("total") or risk_map.get("欠税公告") or 0),
        "mortgages_count": int((rdims.get("chattel_mortgage") or {}).get("total") or risk_map.get("动产抵押") or 0),
        "factory_lines": _s(factory.get("产线数"), "-"),
        "factory_products": _i(factory.get("主要产品数")) or 0,
        "factory_workers": _s(factory.get("普工人数") or factory.get("工厂规模") or profile.get("工厂规模标签") or profile.get("工厂规模"), "-"),
        "factory_scale": _s(factory.get("工厂规模") or profile.get("工厂规模标签") or profile.get("工厂规模"), "-"),
        "factory_equipment": _s(factory.get("主要设备"), "-"),
        "monthly_production": _s(factory.get("月产能"), "-"),
        "channel_nodes": chan_nodes,
        "customers_count": len(top_custs),
        "bidding_count": _i(bid.get("bid_count")) or 0,
        "recruitment_jobs": _i(rec.get("当前在招") or rec.get("在招岗位")) or 0,
        "rankings_total": _i(op.get("上榜记录")) or len(rankings),
        "top_ranking": top_rank_str,
        "risk_dual_track": risk_dual,
        "cert_expiry": cert_exp,
    }


def _sample_peer_raw(peer_name: str, idx: int) -> Dict[str, Any]:
    """Deterministic, clearly marked dry-run sample profile for a peer supplier (with dual-track risk & cert expiry)."""
    today = dt.date.today()
    tier = idx % 3
    if tier == 0:
        exp_120 = (today + dt.timedelta(days=120)).isoformat()
        return {
            "name": f"{peer_name}【样例演练】",
            "is_primary": False,
            "dry_run": True,
            "operating_status": "存续（样例）",
            "registered_capital": "人民币 12.50亿",
            "establish_date": "2012-06-18",
            "hitech_count": 3,
            "cert_total": 140,
            "enterprise_qual_total": 16,
            "iso_cert": "ISO9001 / IATF16949",
            "hearings_count": 12,
            "enforcement_count": 1,
            "dishonest_count": 0,
            "restriction_count": 0,
            "penalties_count": 0,
            "anomalies_count": 0,
            "mortgages_count": 0,
            "factory_lines": "10",
            "factory_products": 42,
            "factory_workers": "500-999人",
            "factory_scale": "大型",
            "channel_nodes": 18,
            "customers_count": 6,
            "bidding_count": 14,
            "recruitment_jobs": 18,
            "rankings_total": 12,
            "top_ranking": "2024年中国500强（样例）",
            "risk_dual_track": {
                "cutoff_date": (today - dt.timedelta(days=365)).isoformat(),
                "hard_veto_count": 0,
                "yellow_light_count": 0,
                "active_redline_count": 0,
                "current_items": [{"category": "开庭公告（近12月/当年案号）", "count": 3, "label": "近12月开庭 3 条（样例）", "redline_tier": "observe"}],
                "historical_items": [{"category": "历史被执行人", "count": 1, "latest_date": "2021-04-12", "label": "12月前历史被执行 1 条（样例）"}],
                "dimensions": {"enforcement": {"total": 1, "current": 0, "historical": 1, "latest_historical": "2021-04-12"}, "court_hearings": {"total": 12, "current": 3, "historical": 9}},
            },
            "cert_expiry": {
                "total_certificates": 140, "enterprise_qual_total": 16, "hitech_total": 3, "hitech_active_count": 1,
                "pollution_active_count": 2, "expiring_90d_count": 0, "expiring_180d_count": 1, "expired_unrenewed_count": 0,
                "warning_level": "半年内续证提示", "warning_headline": f"高企认证 120 天后到期({exp_120})；排污许可 2 项在期有效（样例）",
            },
        }
    if tier == 1:
        return {
            "name": f"{peer_name}【样例演练】",
            "is_primary": False,
            "dry_run": True,
            "operating_status": "存续（样例）",
            "registered_capital": "人民币 5000万",
            "establish_date": "2018-09-10",
            "hitech_count": 1,
            "cert_total": 12,
            "enterprise_qual_total": 2,
            "iso_cert": "ISO9001:2015",
            "hearings_count": 18,
            "enforcement_count": 1,
            "dishonest_count": 0,
            "restriction_count": 0,
            "penalties_count": 1,
            "anomalies_count": 0,
            "mortgages_count": 2,
            "factory_lines": "4",
            "factory_products": 15,
            "factory_workers": "100-499人",
            "channel_nodes": 7,
            "customers_count": 2,
            "bidding_count": 4,
            "recruitment_jobs": 5,
            "rankings_total": 2,
            "top_ranking": "省级专精特新（样例）",
            "risk_dual_track": {
                "cutoff_date": (today - dt.timedelta(days=365)).isoformat(),
                "hard_veto_count": 0,
                "yellow_light_count": 1,
                "active_redline_count": 1,
                "current_items": [{"category": "行政处罚（近12月）", "count": 1, "label": "近12月行政处罚 1 次（样例）", "redline_tier": "yellow_light"}],
                "historical_items": [{"category": "历史被执行人", "count": 1, "latest_date": "2022-03-01", "label": "12月前历史被执行 1 条（样例）"}],
                "dimensions": {"penalties": {"total": 1, "current": 1, "historical": 0}, "enforcement": {"total": 1, "current": 0, "historical": 1, "latest_historical": "2022-03-01"}, "court_hearings": {"total": 18, "current": 6, "historical": 12}, "chattel_mortgage": {"total": 2, "current": 1, "historical": 1}},
            },
            "cert_expiry": {
                "total_certificates": 12, "enterprise_qual_total": 2, "hitech_total": 1, "hitech_active_count": 0,
                "pollution_active_count": 0, "expiring_90d_count": 0, "expiring_180d_count": 0, "expired_unrenewed_count": 1,
                "warning_level": "证照已过期，未见续证", "warning_headline": "高企认证已过期(2025-11-30，未见续证，样例)",
            },
        }
    return {
        "name": f"{peer_name}【样例演练】",
        "is_primary": False,
        "dry_run": True,
        "operating_status": "存续（样例）",
        "registered_capital": "人民币 2000万",
        "establish_date": "2020-04-03",
        "hitech_count": 0,
        "cert_total": 2,
        "enterprise_qual_total": 0,
        "iso_cert": "-",
        "hearings_count": 35,
        "enforcement_count": 3,
        "dishonest_count": 0,
        "restriction_count": 1,
        "penalties_count": 1,
        "anomalies_count": 1,
        "mortgages_count": 2,
        "factory_lines": "2",
        "factory_products": 8,
        "factory_workers": "50-99人",
        "channel_nodes": 3,
        "customers_count": 1,
        "bidding_count": 1,
        "recruitment_jobs": 2,
        "risk_dual_track": {
            "cutoff_date": (today - dt.timedelta(days=365)).isoformat(),
            "hard_veto_count": 1,
            "yellow_light_count": 1,
            "active_redline_count": 2,
            "current_items": [{"category": "限制高消费（近12月）", "count": 1, "label": "近12月限高令 1 条（样例）", "redline_tier": "hard_veto"}],
            "historical_items": [],
            "dimensions": {"consumption_restrictions": {"total": 1, "current": 1, "historical": 0}, "enforcement": {"total": 3, "current": 2, "historical": 1}, "court_hearings": {"total": 35, "current": 15, "historical": 20}},
        },
        "cert_expiry": {
            "total_certificates": 2, "enterprise_qual_total": 0, "hitech_total": 0, "hitech_active_count": 0,
            "pollution_active_count": 0, "expiring_90d_count": 0, "expiring_180d_count": 0, "expired_unrenewed_count": 0,
            "warning_level": "公开证照缺口待核", "warning_headline": "母公司公开库未见高企/排污许可（样例）",
        },
    }


def build_peer_comparison_table(
    model: Mapping[str, Any],
    forensics: Mapping[str, Any],
    payload: Optional[Mapping[str, Any]] = None,
    *,
    peer_benchmarks: Sequence[Mapping[str, Any]] = (),
    peer_suppliers: Sequence[str] = (),
    dry_run: bool = False,
) -> List[Dict[str, Any]]:
    """Build ranked side-by-side multi-supplier comparison table using identical Dual-Track Risk & 6-Dim rubric."""
    clean_peers = [str(p or "").strip() for p in peer_suppliers if str(p or "").strip()]
    primary_name = _s(model.get("subject_name"), "")
    clean_peers = [p for p in dict.fromkeys(clean_peers) if p != primary_name]

    peer_raws: List[Dict[str, Any]] = [dict(x) for x in peer_benchmarks if isinstance(x, Mapping) and x.get("name")]
    if not peer_raws and dry_run and clean_peers:
        peer_raws = [_sample_peer_raw(pn, idx) for idx, pn in enumerate(clean_peers)]
    if not peer_raws:
        return []

    primary_raw = extract_primary_benchmark_raw(model, forensics, payload)
    entries = [compute_supplier_benchmark_entry(primary_raw)]
    seen_names = {entries[0]["name"]}
    for pr in peer_raws:
        entry = compute_supplier_benchmark_entry(pr)
        if entry["name"] not in seen_names:
            seen_names.add(entry["name"])
            entries.append(entry)

    if len(entries) < 2:
        return []

    # Sort: 1) Hard veto last, 2) Yellow-light after green, 3) Higher weighted score first
    entries.sort(
        key=lambda e: (
            2 if e["veto_triggered"] else (1 if e.get("yellow_triggered") else 0),
            -float(e["weighted_score"]),
            0 if e["is_primary"] else 1,
        )
    )
    green_rank = 0
    for rank_i, item in enumerate(entries, start=1):
        item["rank"] = f"第 {rank_i} 名"
        item["rank_num"] = rank_i
        if item["veto_triggered"]:
            item["recommendation"] = "暂缓准入并由法务核查"
        elif item.get("yellow_triggered"):
            item["recommendation"] = "整改复核后考察"
        else:
            green_rank += 1
            if green_rank == 1:
                item["recommendation"] = "首选主供候选（优先定标）"
            elif green_rank == 2 and float(item["weighted_score"]) >= 75.0:
                item["recommendation"] = "核心二供候选（并行驻厂）"
            elif float(item["weighted_score"]) >= 68.0:
                item["recommendation"] = "备选候选（补齐证照核验）"
            else:
                item["recommendation"] = "审慎考察候选"
    return entries
