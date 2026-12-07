#!/usr/bin/env python3
"""Supplier Admission Weighted Matrix & Veto Check model for supplier-evaluation-skill."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Mapping, Optional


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
        {"id": "SE-04", "dimension": "账期与财务 clues", "criterion": "平台账期风险标签与资产受限线索", "weight": 0.10, "fact": "平台账期标签：常规账期；动产抵押 1 条（样例）", "disclosed": True, "audit_guide": "平台账期标签不代替财报审计；必须核验流动比率与应收应付账期"},
        {"id": "SE-05", "dimension": "产线与产能线索", "criterion": "产线数、月产能与主要生产设备", "weight": 0.15, "fact": "产线 6 条、普工 180 人、质检 18 人（样例）", "disclosed": True, "audit_guide": "驻厂核验实际开机率、核心工序自制/外协比例及瓶颈产能"},
        {"id": "SE-06", "dimension": "品控与体系认证", "criterion": "ISO9001/IATF16949 等管理体系认证", "weight": 0.10, "fact": "ISO9001:2015（样例，有效期待原件核验）", "disclosed": True, "audit_guide": "验看认证证书原件、审核范围是否覆盖采购料号及最近监督审报告"},
        {"id": "SE-07", "dimension": "渠道与客户稳定性", "criterion": "下游客户生态与渠道合作广度", "weight": 0.10, "fact": "公开渠道节点 14 家（与目标主体归属待验，样例）", "disclosed": True, "audit_guide": "核验前五大客户合作年限、交期达成率与单一客户依赖度"},
        {"id": "SE-08", "dimension": "用工与扩产稳定", "criterion": "在招岗位与一线技工招聘动态", "weight": 0.10, "fact": "在招岗位 12 个（仅反映平台公开招募窗口，样例）", "disclosed": True, "audit_guide": "现场确认产线人员稳定性与关键技工流失率"},
    ]
    return {
        "is_demo_sample": True,
        "subject_name": enterprise or "示例精密制造有限公司",
        "banner_note": "【样例演练（非实采数据）】当前处于离线 --dry-run 且未配置缓存报告，采用标注样例展示可编辑加权打分卡及红线核查结构；正式评估请接入实时公开数据源。",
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
    }
