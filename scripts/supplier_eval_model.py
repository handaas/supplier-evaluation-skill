#!/usr/bin/env python3
"""Supplier Admission Weighted Matrix & Veto Check model for supplier-evaluation-skill."""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple


PEER_RUBRIC_WEIGHTS: Tuple[Tuple[str, str, float], ...] = (
    ("compliance_credit", "司法信用与合规红线", 0.30),
    ("capital_tenure", "主体资信与注册资本", 0.15),
    ("qualification", "高新与专业资质认证", 0.20),
    ("factory_capacity", "产线产能与工厂信号", 0.15),
    ("channel_bidding", "渠道生态与招投标履历", 0.10),
    ("stability", "资产稳健与用工活力", 0.10),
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


def _sample_supplier_model(enterprise: str) -> Dict[str, Any]:
    name = f"{enterprise or '示例精密制造有限公司'}【样例演练】"
    criteria = [
        {"id": "SE-01", "dimension": "司法与信用红线", "criterion": "失信/被执行/限高/破产核查", "weight": 0.20, "fact": "限高 0 条、开庭公告 1 条（样例）", "disclosed": True, "audit_guide": "核对企查/裁判文书原件，确认无失信、无重大保全冻结"},
        {"id": "SE-02", "dimension": "税务与行政合规", "criterion": "行政处罚、经营异常及欠税排查", "weight": 0.15, "fact": "行政处罚 0 条、欠税 0 条（样例）", "disclosed": True, "audit_guide": "索取近一年完税证明及环保/安监/市场监管合规函"},
        {"id": "SE-03", "dimension": "主体与资本资信", "criterion": "实缴资本规模与经营存续年限", "weight": 0.10, "fact": "注册资本 3000万，实缴率 80.0%，成立 9 年（样例）", "disclosed": True, "audit_guide": "核对实缴出资证明及资产负债表所有者权益"},
        {"id": "SE-04", "dimension": "账期与财务线索", "criterion": "平台账期风险标签与资产受限线索", "weight": 0.10, "fact": "平台账期标签：常规账期；动产抵押 1 条（样例）", "disclosed": True, "audit_guide": "平台账期标签不代替财报审计；必须核验流动比率与应收应付账期"},
        {"id": "SE-05", "dimension": "产线与产能线索", "criterion": "产线数、月产能与主要生产设备", "weight": 0.15, "fact": "产线 6 条、普工 180 人、质检 18 人（样例）", "disclosed": True, "audit_guide": "驻厂核验实际开机率、核心工序自制/外协比例及瓶颈产能"},
        {"id": "SE-06", "dimension": "品控与体系认证", "criterion": "ISO9001/IATF16949 等管理体系认证", "weight": 0.10, "fact": "ISO9001:2015（样例，有效期待原件核验）", "disclosed": True, "audit_guide": "验看认证证书原件、审核范围是否覆盖采购料号及最近监督审报告"},
        {"id": "SE-07", "dimension": "渠道与客户稳定性", "criterion": "下游客户生态与渠道合作广度", "weight": 0.10, "fact": "公开渠道节点 14 家（与目标主体归属待验，样例）", "disclosed": True, "audit_guide": "核验前五大客户合作年限、交期达成率与单一客户依赖度"},
        {"id": "SE-08", "dimension": "用工与扩产稳定", "criterion": "在招岗位与一线技工招聘动态", "weight": 0.10, "fact": "在招岗位 12 个（仅反映平台公开招募窗口，样例）", "disclosed": True, "audit_guide": "现场确认产线人员稳定性与关键技工流失率"},
    ]
    return {
        "is_demo_sample": True,
        "subject_name": enterprise or "示例精密制造有限公司",
        "banner_note": "【样例演练（非实采数据）】当前处于离线演练模式且未配置缓存报告，采用标注样例展示可编辑加权打分卡及红线核查结构；正式评估请接入实时公开商业与政务信息。",
        "subject_confirmed": False,
        "confirm_reason": "离线 --dry-run 演练模式（主体未实采）",
        "verdict_level": "样例演练 · 不构成准入结论",
        "verdict_recommendation": "人工现场审厂 + 填写 Sheet2 人工评分区",
        "verdict_summary": "本模型只沉淀公开线索；未输入人工核验分（1-5分）前绝不自动输出综合推荐分。",
        "methodology_note": (
            "1) 禁止对未验证字段默认赋分，Sheet2 人工评分区留空待审厂专家录入（1-5分）；"
            "2) 工厂平台产线/设备/账期字段仅为线索，不直接替代现场产能审厂与财报审计；"
            "3) 失信、限高、破产、严重违法或吊销触发一票否决预警。"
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
        "veto_checks": [
            {"item": "失信被执行人", "status": "未发现异常（样例）", "value": "0", "triggered": False},
            {"item": "限制高消费", "status": "未发现异常（样例）", "value": "0", "triggered": False},
            {"item": "破产/清算", "status": "未发现异常（样例）", "value": "0", "triggered": False},
            {"item": "严重违法失信", "status": "未发现异常（样例）", "value": "0", "triggered": False},
            {"item": "欠税公告", "status": "未发现异常（样例）", "value": "0", "triggered": False},
            {"item": "开庭公告与行政处罚", "status": "需人工核验", "value": "开庭 1 条 / 处罚 0 条（样例）", "triggered": False},
        ],
        "criteria": criteria,
        "audit_checklist": [
            {"id": "FA-01", "area": "营业资质与股权", "check": "核查营业执照、原厂/代理授权书及实缴资本证明", "evidence": "主体确认与资本实缴核验"},
            {"id": "FA-02", "area": "生产与瓶颈产能", "check": "现场抽查产线数量（线索：6条）、设备铭牌与实际班产记录", "evidence": "产线/设备台账抽盘"},
            {"id": "FA-03", "area": "品质与体系", "check": "验看管理体系证书原件、来料/制程/出货检验记录（IQC/IPQC/OQC）", "evidence": "质量体系文件与不良率统计"},
            {"id": "FA-04", "area": "财务与账期抗压", "check": "审阅近两年财务报表、银行流水及最大授信额度", "evidence": "经审计财报与授信函"},
            {"id": "FA-05", "area": "司法与应急替代", "check": "评估历史涉诉案件是否影响连续供货，制定 B-Plan 备选供应商", "evidence": "裁判文书及应急预案"},
        ],
        "risk_rows": [
            {"风险维度": "开庭公告", "记录数": 1},
            {"风险维度": "动产抵押", "记录数": 1},
            {"风险维度": "行政处罚", "记录数": 0},
            {"风险维度": "经营异常", "记录数": 0},
            {"风险维度": "限制高消费", "记录数": 0},
            {"风险维度": "严重违法", "记录数": 0},
            {"风险维度": "欠税公告", "记录数": 0},
            {"风险维度": "破产重整", "记录数": 0},
        ],
    }


def build_supplier_scorecard_model(payload: Mapping[str, Any], *, dry_run: bool = False) -> Dict[str, Any]:
    """Build transparent procurement supplier scorecard & veto check model without unvalidated auto-scores."""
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

    hearings = [dict(r) for r in (core.get("se_hearings") or []) if isinstance(r, Mapping)]
    restrictions = [dict(r) for r in (core.get("se_restrictions") or []) if isinstance(r, Mapping)]
    penalties = [dict(r) for r in (core.get("se_penalties") or []) if isinstance(r, Mapping)]
    anomalies = [dict(r) for r in (core.get("se_anomalies") or []) if isinstance(r, Mapping)]
    mortgages = [dict(r) for r in (core.get("se_mortgages") or []) if isinstance(r, Mapping)]
    serious = [dict(r) for r in (core.get("se_serious_violations") or []) if isinstance(r, Mapping)]
    tax_arrears = [dict(r) for r in (core.get("se_tax_arrears") or []) if isinstance(r, Mapping)]
    bankruptcy = [dict(r) for r in (core.get("se_bankruptcy") or []) if isinstance(r, Mapping)]

    op_status = _s(profile.get("经营状态"))
    stat_red = any(k in op_status for k in ("注销", "吊销", "清算", "停业"))

    def _veto(label: str, count_val: Optional[int], rows_len: int, *, red_if_gt0: bool = True) -> Dict[str, Any]:
        eff = count_val if count_val is not None else (rows_len if rows_len > 0 else None)
        if eff is None:
            return {"item": label, "status": "未披露/待查", "value": "-", "triggered": False}
        if eff > 0 and red_if_gt0:
            return {"item": label, "status": "触发红线预警", "value": f"{eff} 条", "triggered": True}
        if eff > 0:
            return {"item": label, "status": "需人工核验", "value": f"{eff} 条", "triggered": False}
        return {"item": label, "status": "公开记录为 0", "value": "0", "triggered": False}

    veto_checks = [
        {"item": "主体身份与经营状态", "status": "触发异常" if stat_red or not subject_confirmed else "已确认", "value": f"确认={subject_confirmed}｜状态={op_status}", "triggered": stat_red or not subject_confirmed},
        _veto("限制高消费", dim_map.get("限制高消费"), len(restrictions)),
        _veto("严重违法失信", dim_map.get("严重违法"), len(serious)),
        _veto("破产/清算", dim_map.get("破产重整"), len(bankruptcy)),
        _veto("欠税公告", dim_map.get("欠税公告"), len(tax_arrears)),
        _veto("行政处罚", dim_map.get("行政处罚"), len(penalties), red_if_gt0=False),
        _veto("经营异常", dim_map.get("经营异常"), len(anomalies), red_if_gt0=False),
        _veto("开庭公告", dim_map.get("开庭公告"), len(hearings), red_if_gt0=False),
    ]

    criteria = [
        {
            "id": "SE-01", "dimension": "司法与信用红线", "criterion": "限高/严重违法/破产及未决涉诉核查", "weight": 0.20,
            "fact": f"限高 {dim_map.get('限制高消费', '-')} / 开庭 {dim_map.get('开庭公告', '-')} / 破产 {len(bankruptcy) if '破产重整' in dim_map or bankruptcy else '-'}",
            "disclosed": bool(risk_rows or hearings or restrictions),
            "audit_guide": "逐件核对案号进展、涉案金额与账户是否冻结",
        },
        {
            "id": "SE-02", "dimension": "税务与行政合规", "criterion": "行政处罚、经营异常及欠税公告排查", "weight": 0.15,
            "fact": f"处罚 {dim_map.get('行政处罚', '-')} / 异常 {dim_map.get('经营异常', '-')} / 欠税 {len(tax_arrears) if '欠税公告' in dim_map or tax_arrears else '-'}",
            "disclosed": bool(risk_rows or penalties or anomalies or tax_arrears),
            "audit_guide": "索取税务局无欠税证明及最近合规整改回单",
        },
        {
            "id": "SE-03", "dimension": "主体与资本资信", "criterion": "注册资本、实缴率与存续年限", "weight": 0.10,
            "fact": f"注册资本 {_s(profile.get('注册资本'))} / 实缴率 {_s(profile.get('资本实缴率'))} / 成立 {_s(profile.get('成立日期'))}",
            "disclosed": any(_s(profile.get(k)) != "-" for k in ("注册资本", "资本实缴率", "成立日期")),
            "audit_guide": "核查出资实缴回单与控股股东连带担保能力",
        },
        {
            "id": "SE-04", "dimension": "账期与资产受限", "criterion": "平台账期标签、动产抵押与经营规模", "weight": 0.10,
            "fact": f"账期标签 {_s(profile.get('账期风险') or factory_clues.get('账期风险'))} / 动产抵押 {dim_map.get('动产抵押', '-')} / 规模 {_s(op_facts.get('人员规模'))}",
            "disclosed": bool(mortgages or op_facts or "动产抵押" in dim_map),
            "audit_guide": "账期标签不代替财报审计；须查验现金流及抵质押余额",
        },
        {
            "id": "SE-05", "dimension": "产线与产能线索", "criterion": "产线数量、月产能与生产设备（需现场核）", "weight": 0.15,
            "fact": f"产线 {_s(factory_clues.get('产线数'))} / 月产能 {_s(factory_clues.get('月产能'))} / 设备 {_s(factory_clues.get('主要设备'))}",
            "disclosed": any(_s(factory_clues.get(k)) != "-" for k in ("产线数", "月产能", "主要设备")),
            "audit_guide": "现场核验产线真实性、稼动率及高峰期交期冗余",
        },
        {
            "id": "SE-06", "dimension": "品控与体系认证", "criterion": "管理体系认证及质检人员配置", "weight": 0.10,
            "fact": f"认证 {_s(factory_clues.get('管理体系认证'))} / 质检人数 {_s(factory_clues.get('质检人数'))}",
            "disclosed": any(_s(factory_clues.get(k)) != "-" for k in ("管理体系认证", "质检人数")),
            "audit_guide": "核对认证原件覆盖范围、监督审核记录与实验室设备",
        },
        {
            "id": "SE-07", "dimension": "渠道与客户生态", "criterion": "关联渠道/供应商分布（非直接代表强弱）", "weight": 0.10,
            "fact": "｜".join(f"{k}:{v}" for k, v in list(channel_facts.items())[:3]) or "未披露渠道统计",
            "disclosed": bool(channel_facts),
            "audit_guide": "抽访标杆客户交付口碑，核实前五大供应商断供预案",
        },
        {
            "id": "SE-08", "dimension": "用工与履约稳定", "criterion": "普工配置及平台在招动态", "weight": 0.10,
            "fact": f"普工 {_s(factory_clues.get('普工人数'))} / 在招岗位 {_s(rec_facts.get('当前在招'))}",
            "disclosed": bool(factory_clues.get("普工人数") or rec_facts),
            "audit_guide": "核实核心技工稳定率及旺季用工弹性",
        },
    ]

    audit_checklist = [
        {"id": "FA-01", "area": "资质与合规", "check": "核对营业执照、行业生产许可及无严重违法/欠税证明", "evidence": _s(profile.get("统一社会信用代码"))},
        {"id": "FA-02", "area": "产线与设备", "check": "现场查验工厂地址、产线开工及核心设备权属", "evidence": _s(factory_clues.get("主要设备"))},
        {"id": "FA-03", "area": "质量体系", "check": "抽查 ISO 证书有效期、来料检验与过程不良记录", "evidence": _s(factory_clues.get("管理体系认证"))},
        {"id": "FA-04", "area": "账期与财务", "check": "获取经审计财报，评估赊销账期违约风险与资产抵质押", "evidence": f"动产抵押 {dim_map.get('动产抵押', '-')} 条"},
        {"id": "FA-05", "area": "司法涉诉隔离", "check": "对照法院文书排查潜在停产、账户查封或专利侵权风险", "evidence": f"开庭 {dim_map.get('开庭公告', '-')} / 限高 {dim_map.get('限制高消费', '-')}"},
    ]

    return {
        "is_demo_sample": False,
        "subject_name": canon,
        "banner_note": f"供应商准入打分卡与核验台账生成时间：{dt.datetime.now().strftime('%Y-%m-%d %H:%M')}；公开字段不作主观自动评级。",
        "subject_confirmed": subject_confirmed,
        "confirm_reason": _s(subj.get("resolve_reason")),
        "verdict_level": _s(verdict.get("level"), "事实观察（不评分）"),
        "verdict_recommendation": _s(verdict.get("recommendation"), "逐项人工核验"),
        "verdict_summary": _s(verdict.get("summary")),
        "methodology_note": (
            "1) 代码不代填未经审厂验证的分数，Sheet2 E列留空待采购/QA委员会手工录入（1-5分）后由公式加权汇总；"
            "2) 工厂平台产线/产能/账期字段仅为公开线索，必须线下验厂确认；"
            "3) 失信/限高/欠税/破产/严重违法触发红线门禁。"
        ),
        "profile": profile or {"企业名称": canon},
        "factory_clues": factory_clues,
        "channel_facts": channel_facts,
        "veto_checks": veto_checks,
        "criteria": criteria,
        "audit_checklist": audit_checklist,
        "risk_rows": risk_rows,
        "peer_comparison": list(core.get("peer_comparison") or []),
    }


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
    """Evaluate ANY supplier candidate (primary or peer) on the EXACT SAME weighted rubric & veto gate."""
    name = _s(raw.get("name"), "候选供应商")
    is_primary = bool(raw.get("is_primary"))
    dry_run = bool(raw.get("dry_run"))

    op_status = _s(raw.get("operating_status"), "-")
    reg_cap = _s(raw.get("registered_capital"), "-")
    cap_wan = parse_capital_wan(raw.get("capital_wan") if raw.get("capital_wan") is not None else reg_cap)
    est_date = _s(raw.get("establish_date"), "-")
    tenure = _calc_tenure_years(est_date)

    hearings = max(0, _i(raw.get("hearings_count")) or 0)
    judgments = max(0, _i(raw.get("judgments_count")) or 0)
    enforcement = max(0, _i(raw.get("enforcement_count")) or 0)
    dishonest = max(0, _i(raw.get("dishonest_count")) or 0)
    restrictions = max(0, _i(raw.get("restriction_count")) or 0)
    penalties = max(0, _i(raw.get("penalties_count")) or 0)
    anomalies = max(0, _i(raw.get("anomalies_count")) or 0)
    serious = max(0, _i(raw.get("serious_violation_count")) or 0)
    bankruptcy = max(0, _i(raw.get("bankruptcy_count")) or 0)
    tax_arrears = max(0, _i(raw.get("tax_arrear_count")) or 0)
    mortgages = max(0, _i(raw.get("mortgages_count")) or 0)

    hitech_cnt = max(0, _i(raw.get("hitech_count")) or 0)
    cert_total_raw = raw.get("cert_total")
    cert_total_i = _i(cert_total_raw)
    iso_cert = _s(raw.get("iso_cert"), "-")

    factory_lines = _s(raw.get("factory_lines"), "-")
    factory_products = _i(raw.get("factory_products")) or 0
    factory_workers = _s(raw.get("factory_workers"), "-")
    factory_equip = _s(raw.get("factory_equipment"), "-")
    channel_nodes = max(0, _i(raw.get("channel_nodes")) or 0)
    customers_cnt = max(0, _i(raw.get("customers_count")) or 0)
    bidding_cnt = max(0, _i(raw.get("bidding_count")) or 0)
    rec_jobs = max(0, _i(raw.get("recruitment_jobs")) or 0)

    # --- 1. Identical Red-Line Veto Gate ---
    veto_reasons: List[str] = []
    if any(k in op_status for k in ("注销", "吊销", "清算", "停业")):
        veto_reasons.append(f"异常存续({op_status})")
    if dishonest > 0:
        veto_reasons.append(f"失信被执行({dishonest})")
    if restrictions > 0:
        veto_reasons.append(f"限制高消费({restrictions})")
    if serious > 0:
        veto_reasons.append(f"严重违法({serious})")
    if bankruptcy > 0:
        veto_reasons.append(f"破产/清算({bankruptcy})")
    if tax_arrears > 0:
        veto_reasons.append(f"欠税公告({tax_arrears})")
    veto_triggered = bool(veto_reasons)

    # --- 2. Identical 6-Dimension Weighted Rubric (0–100 each) ---
    # D1: 司法信用与合规红线 (30%)
    s1 = 100.0
    if veto_triggered:
        s1 -= 60.0
    if enforcement > 0:
        s1 -= min(22.0, 8.0 + enforcement * 2.0)
    if hearings > 200:
        s1 -= 24.0
    elif hearings > 50:
        s1 -= 16.0
    elif hearings > 10:
        s1 -= 10.0
    elif hearings > 0:
        s1 -= 5.0
    s1 -= min(18.0, (penalties + anomalies) * 6.0)
    s1 = max(0.0, min(100.0, round(s1, 1)))

    # D2: 主体资信与注册资本 (15%)
    if cap_wan is None:
        s2 = 55.0
    elif cap_wan >= 100000.0:
        s2 = 95.0
    elif cap_wan >= 10000.0:
        s2 = 88.0
    elif cap_wan >= 3000.0:
        s2 = 78.0
    elif cap_wan >= 1000.0:
        s2 = 68.0
    else:
        s2 = 58.0
    if tenure is not None:
        if tenure >= 10:
            s2 += 5.0
        elif tenure >= 5:
            s2 += 3.0
    s2 = max(0.0, min(100.0, round(s2, 1)))

    # D3: 高新与专业资质认证 (20%)
    s3 = 35.0
    if hitech_cnt >= 2:
        s3 += 35.0
    elif hitech_cnt == 1:
        s3 += 25.0
    if cert_total_i is not None:
        if cert_total_i >= 10:
            s3 += 25.0
        elif cert_total_i >= 3:
            s3 += 18.0
        elif cert_total_i >= 1:
            s3 += 10.0
    if iso_cert != "-":
        s3 += 15.0
    s3 = max(0.0, min(100.0, round(s3, 1)))

    # D4: 产线产能与工厂信号 (15%)
    s4 = 45.0
    if factory_lines != "-":
        s4 += 20.0
    if factory_products > 0 or factory_equip != "-":
        s4 += 20.0
    if factory_workers != "-":
        s4 += 15.0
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

    # D6: 资产稳健与用工活力 (10%)
    s6 = 75.0
    if mortgages > 0:
        s6 -= min(25.0, mortgages * 8.0)
    if rec_jobs >= 5:
        s6 += 15.0
    elif rec_jobs >= 1:
        s6 += 8.0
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
        veto_status = f"一票否决（{'、'.join(veto_reasons[:3])}）"
        recommendation = "一票否决/暂缓准入"
    elif hearings > 0 or enforcement > 0 or penalties > 0 or anomalies > 0:
        veto_status = "通过（无红线，需复核涉诉/合规）"
        recommendation = "优先入围候选" if weighted_score >= 78.0 else ("常规复核候选" if weighted_score >= 65.0 else "审慎考察候选")
    else:
        veto_status = "通过（无公开红线）"
        recommendation = "优先入围候选" if weighted_score >= 78.0 else ("常规复核候选" if weighted_score >= 65.0 else "审慎考察候选")

    cert_parts = [f"高新 {hitech_cnt} 项"]
    if cert_total_i is not None:
        cert_parts.append(f"资质总览 {cert_total_i} 项")
    if iso_cert != "-":
        cert_parts.append(f"体系:{iso_cert[:28]}")
    hitech_cert_display = " / ".join(cert_parts)

    lit_parts = [f"开庭 {hearings}"]
    if judgments > 0:
        lit_parts.append(f"裁判 {judgments}")
    lit_parts.append(f"被执行 {enforcement}")
    lit_parts.append(f"失信 {dishonest}")
    lit_parts.append(f"限高 {restrictions}")
    litigation_display = " / ".join(lit_parts)
    litigation_count = hearings + enforcement + dishonest + restrictions

    fc_parts: List[str] = []
    if factory_lines != "-":
        fc_parts.append(f"产线 {factory_lines}")
    if factory_products > 0:
        fc_parts.append(f"主要产品 {factory_products} 项")
    if factory_workers != "-":
        fc_parts.append(f"用工 {factory_workers}")
    if bidding_cnt > 0:
        fc_parts.append(f"公开标讯 {bidding_cnt} 条")
    if customers_cnt > 0:
        fc_parts.append(f"披露客户 {customers_cnt} 家")
    elif channel_nodes > 0:
        fc_parts.append(f"渠道节点 {channel_nodes} 家")
    factory_channel_display = " ｜ ".join(fc_parts) if fc_parts else "公开工厂/渠道信号有限（待驻厂核验）"

    return {
        "name": name,
        "role": "主评估主体" if is_primary else "候选对比商",
        "is_primary": is_primary,
        "weighted_score": weighted_score,
        "weighted_score_display": f"{weighted_score:.1f} 分（基准参考）",
        "veto_triggered": veto_triggered,
        "veto_status": veto_status,
        "veto_reasons": "、".join(veto_reasons) if veto_reasons else "无",
        "registered_capital": reg_cap,
        "capital_wan": cap_wan,
        "operating_status": op_status,
        "establish_date": est_date,
        "hitech_count": hitech_cnt,
        "cert_total_display": str(cert_total_i) if cert_total_i is not None else "-",
        "hitech_cert_display": hitech_cert_display,
        "litigation_count": litigation_count,
        "hearings_count": hearings,
        "enforcement_count": enforcement,
        "dishonest_count": dishonest,
        "restriction_count": restrictions,
        "litigation_display": litigation_display,
        "factory_channel_display": factory_channel_display,
        "sub_scores": sub_scores,
        "recommendation": recommendation,
        "dry_run": dry_run,
    }


def extract_primary_benchmark_raw(
    model: Mapping[str, Any],
    forensics: Mapping[str, Any],
    payload: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Extract comparable public metrics for the primary supplier to feed the shared benchmark rubric."""
    profile = model.get("profile") or {}
    factory = model.get("factory_clues") or {}
    channel = model.get("channel_facts") or {}
    risk_map = {
        str(r.get("风险维度") or ""): (_i(r.get("记录数")) or 0)
        for r in (model.get("risk_rows") or [])
        if isinstance(r, Mapping)
    }
    veto_map = {
        str(v.get("item") or ""): v
        for v in (model.get("veto_checks") or [])
        if isinstance(v, Mapping)
    }
    qual = forensics.get("qual_summary") or {}
    bid = forensics.get("bidding_summary") or {}
    core = (payload or {}).get("core_analysis") or {}
    rec = core.get("se_recruitment") or {}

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

    def _v_cnt(dim_key: str, veto_key: str) -> int:
        if dim_key in risk_map:
            return risk_map[dim_key]
        v = veto_map.get(veto_key)
        if v:
            return _i(v.get("value")) or (1 if v.get("triggered") else 0)
        return 0

    return {
        "name": _s(model.get("subject_name"), "主评估供应商"),
        "is_primary": True,
        "dry_run": bool(model.get("is_demo_sample")),
        "operating_status": _s(profile.get("经营状态"), "-"),
        "registered_capital": _s(profile.get("注册资本"), "-"),
        "establish_date": _s(profile.get("成立日期"), "-"),
        "hitech_count": _i(qual.get("hitech_count")) or 0,
        "cert_total": _i(qual.get("cert_total")),
        "iso_cert": _s(factory.get("管理体系认证"), "-"),
        "hearings_count": _v_cnt("开庭公告", "开庭公告"),
        "judgments_count": risk_map.get("裁判文书", 0),
        "enforcement_count": risk_map.get("被执行人", 0),
        "dishonest_count": _v_cnt("失信被执行人", "失信被执行人"),
        "restriction_count": _v_cnt("限制高消费", "限制高消费"),
        "penalties_count": _v_cnt("行政处罚", "行政处罚"),
        "anomalies_count": _v_cnt("经营异常", "经营异常"),
        "serious_violation_count": _v_cnt("严重违法", "严重违法失信"),
        "bankruptcy_count": _v_cnt("破产重整", "破产/清算"),
        "tax_arrear_count": _v_cnt("欠税公告", "欠税公告"),
        "mortgages_count": risk_map.get("动产抵押", 0),
        "factory_lines": _s(factory.get("产线数"), "-"),
        "factory_products": _i(factory.get("主要产品数")) or 0,
        "factory_workers": _s(factory.get("普工人数") or profile.get("工厂规模"), "-"),
        "factory_equipment": _s(factory.get("主要设备"), "-"),
        "channel_nodes": chan_nodes,
        "customers_count": len(top_custs),
        "bidding_count": _i(bid.get("bid_count")) or 0,
        "recruitment_jobs": _i(rec.get("当前在招") or rec.get("在招岗位")) or 0,
    }


def _sample_peer_raw(peer_name: str, idx: int) -> Dict[str, Any]:
    """Deterministic, clearly marked dry-run sample profile for a peer supplier."""
    tier = idx % 3
    if tier == 0:
        return {
            "name": f"{peer_name}【样例演练】",
            "is_primary": False,
            "dry_run": True,
            "operating_status": "存续（样例）",
            "registered_capital": "人民币 12.50亿",
            "establish_date": "2012-06-18",
            "hitech_count": 3,
            "cert_total": 14,
            "iso_cert": "ISO9001 / IATF16949",
            "hearings_count": 12,
            "enforcement_count": 0,
            "dishonest_count": 0,
            "restriction_count": 0,
            "penalties_count": 0,
            "anomalies_count": 0,
            "mortgages_count": 0,
            "factory_lines": "10",
            "factory_products": 42,
            "factory_workers": "500-999人",
            "channel_nodes": 18,
            "customers_count": 6,
            "bidding_count": 14,
            "recruitment_jobs": 18,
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
            "cert_total": 5,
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
    """Build ranked side-by-side multi-supplier comparison table using the exact same rubric."""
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

    entries.sort(key=lambda e: (1 if e["veto_triggered"] else 0, -float(e["weighted_score"]), 0 if e["is_primary"] else 1))
    for rank_i, item in enumerate(entries, start=1):
        item["rank"] = f"第 {rank_i} 名"
        item["rank_num"] = rank_i
    return entries
