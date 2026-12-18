#!/usr/bin/env python3
"""Direct multi-MCP composition for the supplier-evaluation report.

Connects to 6 MCP servers (or reads cached reports for dry-run), runs
cross-domain analysis, and assembles a rich report payload that no single
atomic skill can produce — including cross-dimensional insights, a specialty
score matrix, and a structured verdict.

Output payload follows the unified JSON skeleton so render_report.py renders it
unchanged.
"""

from __future__ import annotations

import ast
import datetime as dt
from pathlib import Path
import runpy
import json
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

import mcp_orchestration as orch
import cross_analysis as xa
from supplier_eval_model import (
    analyze_certificate_expiry,
    build_peer_comparison_table,
    build_supplier_scorecard_model,
)
from supplier_forensics import build_supplier_forensics, probe_peer_benchmarks, probe_supplier_deep
from supplier_conclusions import synthesize_supplier_conclusions
from cross_analysis import (
    _pick,
    _i,
    _base,
    _risk,
    _operation,
    _channel,
    _factory,
    _recruitment,
    _investments,
)

repair_fusion_caliber = runpy.run_path(str(Path(__file__).with_name("fusion_evidence.py")))["repair_fusion_caliber"]


REPORT_TYPE = "supplier_evaluation_direct"
BANNER = "供应商评估报告"

# --------------------------------------------------------------------------- #
# Per-domain detail extractors
# --------------------------------------------------------------------------- #
_BASE_FIELDS = [
    ("企业名称", ("企业名称", "name", "名称")),
    (
        "统一社会信用代码",
        ("统一社会信用代码", "socialCreditCode", "scCode", "信用代码"),
    ),
    ("法定代表人", ("法定代表人", "legalRepresentative", "法人代表")),
    ("企业类型", ("企业类型", "enterpriseType")),
    ("行业", ("行业", "industry", "industryName")),
    ("注册资本", ("注册资本", "regCapital", "regCapitalValue")),
    ("实缴资本", ("实缴资本", "realCapital", "paidInCapital")),
    ("成立日期", ("成立日期", "foundTime", "成立时间")),
    ("经营状态", ("经营状态", "operStatus")),
    ("注册地址", ("注册地址", "address", "addressValue")),
    ("经营范围", ("经营范围", "businessScope")),
]


def _base_kv(data: Mapping[str, Any]) -> Dict[str, str]:
    base = _base(data)
    out: Dict[str, str] = {}
    for label, keys in _BASE_FIELDS:
        v = _pick(base, *keys)
        if v not in (None, "", "-"):
            out[label] = str(v)
    # also surface paid-in rate if present in the cached-report base
    rate = _pick(base, "资本实缴率", "实缴率")
    if rate:
        out["资本实缴率"] = str(rate)
    return out


_RISK_DIMS = [
    ("失信被执行人", "dishonest"),
    ("限制高消费", "restrictions"),
    ("严重违法", "serious_violations"),
    ("欠税公告", "tax_arrears"),
    ("行政处罚", "penalties"),
    ("经营异常", "anomalies"),
    ("被执行人", "enforcement"),
    ("破产案件", "bankruptcy"),
    ("动产抵押", "mortgages"),
    ("知识产权出质", "ip_pledge"),
    ("开庭公告", "court_hearings"),
    ("法院公告", "court_announcements"),
    ("裁判文书", "judgments"),
]


def _risk_dim_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    risk = _risk(data)
    rows = []
    for label, key in _RISK_DIMS:
        total_key = key + "_total"
        tot = _i(risk.get(total_key))
        val = risk.get(key)
        count = tot if (tot is not None and tot > 0) else (len(val) if isinstance(val, list) and val else 0)
        if count > 0:
            rows.append({"风险维度": label, "记录数": str(count)})
    return rows


def _hearing_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Court hearing detail records."""
    rows = []
    for h in (_risk(data).get("court_hearings") or [])[:25]:
        if not isinstance(h, dict):
            continue
        case_no = _pick(h, "relatedCaseNumber", "caseNo", "caseNumber", "caCaseNo", "案号")
        hearing_date = _pick(
            h,
            "hearingDate",
            "courtTime",
            "startDate",
            "publishDate",
            "noticeDate",
            "开庭日期",
            "发布日期",
        )
        related_party = _pick(h, "enterpriseName", "partyName", "relatedEntity", "当事人", "相关主体")
        if not related_party and isinstance(h.get("caseRelatedPerson"), list):
            p_names = [
                str(p.get("name") or "").strip()
                for p in h["caseRelatedPerson"]
                if isinstance(p, dict) and str(p.get("name") or "").strip()
            ]
            if p_names:
                related_party = "、".join(p_names[:3]) + (f" 等{len(p_names)}方" if len(p_names) > 3 else "")
        rows.append(
            {
                "案号": str(case_no or "-"),
                "案由": str(_pick(h, "case_reason", "caseReason", "案由") or "-"),
                "法院": str(_pick(h, "publishUnit", "court", "法院") or "-"),
                "相关主体": str(related_party or "-"),
                "开庭/发布日期": str(hearing_date or "-"),
                "公告类型": str(_pick(h, "caseType", "公告类型") or "开庭公告"),
                "去重键状态": (
                    "案号+日期可用"
                    if case_no and hearing_date
                    else ("仅案号可用" if case_no else "缺少案号或日期，无法逐案去重")
                ),
            }
        )
    return rows


def _restriction_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Consumption restriction (限高) detail records."""
    rows = []
    for r in (_risk(data).get("restrictions") or [])[:20]:
        if not isinstance(r, dict):
            continue
        applicant = r.get("efLimitedApplicant")
        if isinstance(applicant, list):
            applicant = "、".join(str(a) for a in applicant)
        rows.append(
            {
                "案号": str(_pick(r, "efCaseNumber", "caseNo", "案号") or "-"),
                "执行法院": str(
                    _pick(r, "efExecutiveCourt", "court", "执行法院") or "-"
                ),
                "申请执行人": str(
                    applicant or _pick(r, "applicant", "申请执行人") or "-"
                ),
                "被限制人": str(_pick(r, "efLimitedPersonName", "被限制人") or "-"),
                "发布日期": str(
                    _pick(
                        r, "efLimitedPersonCasePublishTime", "publishDate", "发布日期"
                    )
                    or "-"
                ),
            }
        )
    return rows


def _anomaly_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Business anomaly (经营异常) detail records."""
    rows = []
    for a in (_risk(data).get("anomalies") or [])[:20]:
        if not isinstance(a, dict):
            continue
        rows.append(
            {
                "列入原因": str(_pick(a, "createReason", "reason", "列入原因") or "-"),
                "决定机关": str(
                    _pick(a, "createAuthority", "department", "决定机关") or "-"
                ),
                "列入日期": str(_pick(a, "createDate", "inDate", "列入日期") or "-"),
                "移出日期": str(
                    _pick(a, "removeDate", "outDate", "移出日期") or "未移出"
                ),
                "状态": "已移出" if (_pick(a, "removeDate", "outDate")) else "在列",
            }
        )
    return rows


def _penalty_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Administrative penalty (行政处罚) detail records."""
    rows = []
    for p in (_risk(data).get("penalties") or [])[:20]:
        if not isinstance(p, dict):
            continue
        if p.get("text") and len(p) <= 2:
            continue
        rows.append(
            {
                "处罚类型": str(_pick(p, "punishType", "处罚类型") or "-"),
                "处罚内容": str(
                    _pick(p, "punishContent", "penaltyContent", "处罚内容") or "-"
                ),
                "决定机关": str(
                    _pick(p, "punishAuthority", "department", "决定机关") or "-"
                ),
                "决定日期": str(
                    _pick(p, "punishDecisionDate", "penaltyDate", "决定日期") or "-"
                ),
                "文号": str(_pick(p, "punishId", "penaltyNo", "文号") or "-"),
            }
        )
    return rows


def _mortgage_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Chattel mortgage (动产抵押) detail records."""
    rows = []
    for m in (_risk(data).get("mortgages") or [])[:20]:
        if not isinstance(m, dict):
            continue
        if m.get("text") and len(m) <= 2:
            continue
        mortgagee = _pick(m, "mortgagee", "抵押权人")
        if not mortgagee and isinstance(m.get("mortgageeList"), list) and m["mortgageeList"]:
            m0 = m["mortgageeList"][0]
            mortgagee = m0.get("name") if isinstance(m0, dict) else str(m0)
        gci = m.get("guaranteedCreditorInfo") if isinstance(m.get("guaranteedCreditorInfo"), dict) else {}
        amt = _pick(m, "pledgeAmount", "金额") or gci.get("amount") or gci.get("term")
        rows.append(
            {
                "登记编号": str(_pick(m, "mortgageId", "mortgageRegNum", "登记编号") or "-"),
                "抵押权人": str(mortgagee or "-"),
                "金额/期限": str(amt or "-"),
                "状态": str(_pick(m, "status", "状态") or "历史登记"),
                "登记日期": str(_pick(m, "date", "regDate", "登记日期") or "-"),
            }
        )
    return rows


def _ranking_rows(data: Mapping[str, Any]) -> List[Dict[str, str]]:
    """Enterprise rankings detail records (世界500强/中国500强等)."""
    rows = []
    for r in (_operation(data).get("rankings") or [])[:35]:
        if not isinstance(r, dict):
            continue
        rows.append({
            "榜单名称": str(_pick(r, "rankingListName", "name") or "-"),
            "榜单级别": str(_pick(r, "rankingListLevel", "rankingListType") or "-"),
            "排名": str(_pick(r, "rank") or "-"),
            "发布年份": str(_pick(r, "rankingListYear", "year") or "-"),
            "发布机构": str(_pick(r, "rankingListInstitution") or "-"),
        })
    return rows


def _enterprise_qual_rows(data: Mapping[str, Any]) -> List[Dict[str, str]]:
    """Enterprise qualification records (企业技术中心/绿色工厂等)."""
    qual = data.get("qualification") if isinstance(data.get("qualification"), Mapping) else {}
    rows = []
    seen: set[tuple[str, str, str, str]] = set()
    for q in (qual.get("enterprise_quals") or [])[:30]:
        if not isinstance(q, dict):
            continue
        qtype = str(_pick(q, "qualificationType", "qualificationClasses") or "-")
        lvl = str(_pick(q, "qualificationLevel") or "-")
        pdate = str(_pick(q, "publishDate", "publishYear") or "-")
        agency = str(_pick(q, "agency") or "-")
        sig = (qtype, lvl, pdate, agency)
        if sig in seen:
            continue
        seen.add(sig)
        rows.append({
            "资质类别": str(_pick(q, "qualificationClasses") or "-"),
            "资质名称": qtype,
            "认定级别": lvl,
            "发布日期": pdate,
            "认定机构": agency,
        })
    return rows


def _operation_kv(data: Mapping[str, Any]) -> Dict[str, str]:
    op = _operation(data)
    scale = op.get("scale") or {}
    out: Dict[str, str] = {}
    for label, keys in [
        ("人员规模", ("staff", "人员规模", "enterpriseScale")),
        ("年营业额", ("turnover", "年营业额", "annualTurnover")),
    ]:
        v = _pick(scale, *keys)
        if v not in (None, "", "-"):
            out[label] = str(v)
    fin_n = _i(op.get("financing_count"))
    if fin_n is not None:
        out["融资轮次"] = str(fin_n)
    rankings_tot = _i(op.get("rankings_total")) or len(op.get("rankings") or [])
    if rankings_tot:
        out["上榜记录"] = str(rankings_tot)
    return out


def _literal(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        if (stripped.startswith("{") and stripped.endswith("}")) or (
            stripped.startswith("[") and stripped.endswith("]")
        ):
            try:
                return ast.literal_eval(stripped)
            except (ValueError, SyntaxError):
                return value
    return value


def _readable_address(value: Any) -> str:
    obj = _literal(value)
    if isinstance(obj, dict):
        prefix = "".join(
            str(obj.get(k) or "") for k in ("province", "city", "district")
        )
        text = (
            str(obj.get("value") or "")
            .strip()
            .replace("中国.", "")
            .replace("中国", "")
            .replace(".", "")
        )
        if prefix:
            index = text.rfind(prefix)
            if index >= 0:
                base = text[index:]
                suffix = base[len(prefix) :]
                city_district = "".join(
                    str(obj.get(k) or "") for k in ("city", "district")
                )
                while city_district and suffix.startswith(city_district):
                    suffix = suffix[len(city_district) :]
                return prefix + suffix
            return prefix
        if text:
            return text
    return str(value) if value not in (None, "", "-") else "-"


def _readable_list(value: Any) -> str:
    obj = _literal(value)
    if isinstance(obj, (list, tuple, set)):
        return "；".join(str(x) for x in obj if x not in (None, "", "-"))
    return str(value) if value not in (None, "", "-") else "-"


def _channel_kv(data: Mapping[str, Any]) -> Dict[str, str]:
    channel = _channel(data)
    out: Dict[str, str] = {}
    search_total = _i(channel.get("search_total"))
    if search_total is not None:
        out["渠道关联搜索返回数"] = str(search_total)
    financial = channel.get("financialStat") or {}
    sales = channel.get("salesStat") or {}
    if isinstance(financial, dict) and financial.get("categoryCount") is not None:
        out["财务维度同行总数"] = str(financial.get("categoryCount"))
    if isinstance(sales, dict) and sales.get("categoryCount") is not None:
        out["销售维度同行总数"] = str(sales.get("categoryCount"))
    out["关系核验状态"] = "关联搜索结果未逐条确认与目标法人的关系" if out else "-"
    return out


def _factory_kv(data: Mapping[str, Any]) -> Dict[str, str]:
    factory = _factory(data)
    out: Dict[str, str] = {}
    if factory.get("factoryName"):
        out["工厂记录名称"] = str(factory["factoryName"])
    if factory.get("factoryNameId"):
        out["工厂记录主体ID"] = str(factory["factoryNameId"])
    if factory.get("factoryAddress"):
        out["工厂地址"] = _readable_address(factory["factoryAddress"])
    capacity_known = any(
        _pick(factory, key) not in (None, "", "-")
        for key in (
            "assemblyLine",
            "boarderStaffNumber",
            "inspectionStaffNumber",
            "monthlyProductionAmountValue",
            "monthlyProductionAmountValue_caps",
        )
    ) or bool(factory.get("mainDeviceList"))
    if capacity_known and factory.get("factoryScale"):
        out["工厂规模标签"] = str(factory["factoryScale"])
    product_count = _i(factory.get("mainProductCount"))
    if product_count is not None:
        out["主要产品统计数"] = str(product_count)
    if not out and not capacity_known:
        return {}
    out["产能证据状态"] = (
        "核心产能字段已返回"
        if capacity_known
        else "产线/人员/设备/月产能未返回，不评价产能"
    )
    out["主体关系状态"] = "需以统一社会信用代码或主体ID人工核验工厂记录归属"
    return out


def _recruitment_kv(data: Mapping[str, Any]) -> Dict[str, str]:
    rec = _recruitment(data)
    out: Dict[str, str] = {}
    for label, key in [("当前在招", "current"), ("近三月招聘", "last_3m")]:
        v = _i(rec.get(key))
        if v is not None:
            out[label] = str(v)
    current = _i(rec.get("current"))
    last3 = _i(rec.get("last_3m"))
    if current is not None and last3 is not None and current == last3:
        out["窗口口径"] = (
            "上游当前值与近三月值相同，两个时间窗口不可区分；"
            "不能视为两次独立招聘信号"
        )
    sal = rec.get("avg_salary")
    if sal not in (None, "", "-"):
        try:
            out["平均薪酬"] = f"{float(str(sal).replace(',', '')):.2f} 元/月"
        except (TypeError, ValueError):
            out["平均薪酬"] = str(sal)
    welfare = rec.get("welfare") or []
    if welfare:
        out["福利标签"] = "、".join(str(x) for x in welfare if x)
    return out


# --------------------------------------------------------------------------- #
# Payload assembly
# --------------------------------------------------------------------------- #
def _quality_nonempty(value: Any) -> bool:
    """0/False are real values; only None/''/[]/{} count as empty."""
    if value is None or value == "":
        return False
    if isinstance(value, dict):
        return any(_quality_nonempty(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_quality_nonempty(v) for v in value)
    return True


def _refresh_quality_report(report: Dict[str, Any]) -> None:
    data_source = report.get("data_source")
    core = report.get("core_analysis")
    if not isinstance(data_source, dict) or not isinstance(core, dict):
        return
    sections = core.get("sections")
    if not isinstance(sections, list):
        return
    declared = [s for s in sections if isinstance(s, dict)]
    populated = sum(
        1 for section in declared if _quality_nonempty(core.get(section.get("key")))
    )
    quality = data_source.get("quality_report")
    if not isinstance(quality, dict):
        quality = {}
    # The composer declares every section it attempted before empty bodies are
    # dropped. Keep that declared total so a review pass cannot turn missing
    # dimensions into a false 100% coverage; grow it only when a section was
    # added, and fall back to the current count for foreign payloads.
    try:
        previous_total = int(quality.get("total_sections") or 0)
    except (TypeError, ValueError):
        previous_total = 0
    total = max(len(declared), populated, previous_total)
    quality["total_sections"] = total
    quality["populated_sections"] = populated
    quality["empty_sections"] = max(0, total - populated)
    quality["coverage_pct"] = round(populated / total * 100) if total else 0
    data_source["quality_report"] = quality


def apply_content_review(
    report: Mapping[str, Any], calls: Any = None
) -> Dict[str, Any]:
    """Offline content repair for a frozen supplier-evaluation report."""
    reviewed = json.loads(json.dumps(report, ensure_ascii=False))
    old_conflict = "上游原等级与司法记录冲突待核验"
    new_conflict = "上游风险等级未在报告中保留；司法暴露需人工核验"
    for key in ("abstract", "summary"):
        if old_conflict in str(reviewed.get(key) or ""):
            reviewed[key] = str(reviewed[key]).replace(old_conflict, new_conflict)
    verdict = reviewed.get("verdict")
    if isinstance(verdict, dict):
        for key in ("summary", "level"):
            if old_conflict in str(verdict.get(key) or ""):
                verdict[key] = str(verdict[key]).replace(old_conflict, new_conflict)
    for metric in reviewed.get("metrics") or []:
        if metric.get("label") == "上游风险评分":
            metric["hint"] = (
                "上游原始评分；接口未返回阈值/方向说明，"
                "存在司法暴露时不得解读为低风险"
            )
        if metric.get("label") == "数据产品账期标签" and "上游原始标签" not in str(
            metric.get("value") or ""
        ):
            metric["value"] = f"{metric.get('value')}（上游原始标签）"
            metric["hint"] = "上游数据产品原始标签；不代表财务稳健或账期可控"
    for record in reviewed.get("representative_records") or []:
        if old_conflict in str(record.get("关键记录") or ""):
            record["关键记录"] = str(record["关键记录"]).replace(
                old_conflict, new_conflict
            )
    core = reviewed.get("core_analysis")
    if isinstance(core, dict):
        profile = core.get("se_profile")
        if isinstance(profile, dict) and profile.get("工厂地址"):
            profile["工厂地址"] = _readable_address(profile["工厂地址"])
        clues = core.get("se_factory_platform_clues")
        if isinstance(clues, dict) and clues.get("管理体系认证"):
            clues["管理体系认证"] = _readable_list(clues["管理体系认证"])
        channel = core.get("se_channel")
        if isinstance(channel, dict):
            relabeled = {}
            for key, value in channel.items():
                if key == "财务分类样本数":
                    relabeled["财务维度同行总数"] = value
                elif key == "销售分类样本数":
                    relabeled["销售维度同行总数"] = value
                else:
                    relabeled[key] = value
            core["se_channel"] = relabeled
        rec = core.get("se_recruitment")
        if isinstance(rec, dict):
            current = _i(rec.get("当前在招"))
            last3 = _i(rec.get("近三月招聘"))
            if current is not None and last3 is not None and current == last3:
                rec["窗口口径"] = (
                    "上游当前值与近三月值相同，两个时间窗口不可区分；"
                    "不能视为两次独立招聘信号"
                )
            salary = rec.get("平均薪酬")
            try:
                rec["平均薪酬"] = f"{float(str(salary).replace(',', '')):.2f} 元/月"
            except (TypeError, ValueError):
                pass
        for section in core.get("sections") or []:
            if section.get("key") == "se_holders":
                note = str(section.get("note") or "")
                extra = "上市/股份公司可能按股份类别返回，不等同自然人股东名单"
                if extra not in note:
                    section["note"] = (note + "；" if note else "") + extra
    for insight in reviewed.get("insights") or []:
        evidence = str(insight.get("evidence") or "")
        evidence = evidence.replace("财务分类样本", "财务维度同行总数").replace(
            "销售分类样本", "销售维度同行总数"
        )
        insight["evidence"] = evidence
    caliber = reviewed.get("caliber")
    if isinstance(caliber, dict):
        note = "字段已整理为可读文本；同行总数按上游 categoryCount 口径标注，未新增推断。"
        if note not in str(caliber.get("limit") or ""):
            caliber["limit"] = str(caliber.get("limit") or "") + note
    _refresh_quality_report(reviewed)
    return reviewed


def build_direct_payload(
    enterprise: str, keyword_type: str, *, dry_run: bool, skills_root: str,
    max_pages: Optional[int] = None, calls: Any = None,
    deep_probe: bool = False, probe_top: int = 10,
    buyer_company: str = "", peer_suppliers: Sequence[str] = (),
) -> Dict[str, Any]:
    # 1. Collect multi-source data (live MCP or cached reports)
    data = orch.collect_direct(
        enterprise, keyword_type, dry_run=dry_run, skills_root=skills_root,
        detail_max_pages=max_pages,
    )
    meta = data.get("_meta") or {}
    evidence = calls
    if evidence is None:
        evidence = data.get("calls")
    if evidence is None:
        evidence = meta.get("calls")
    resolved = meta.get("resolved") or {}
    canon = resolved.get("enterprise") or enterprise
    errors = meta.get("errors") or {}
    source_mode = "live_mcp" if meta.get("source") == "live" else "cached_reports"
    identity_base = _base(data)
    identity_name = str(_pick(identity_base, "企业名称", "name", "名称") or "").strip()
    identity_code = str(
        _pick(identity_base, "统一社会信用代码", "socialCreditCode", "信用代码") or ""
    ).strip()
    subject_confirmed = (
        identity_name not in ("", "-")
        and identity_code not in ("", "-")
        and identity_name == canon
    )
    subject_reason = (
        "工商基础信息中的企业名称和统一社会信用代码已返回"
        if subject_confirmed
        else "工商基础信息未返回可核验企业名称及统一社会信用代码"
    )

    if errors:
        for k, msg in list(errors.items())[:5]:
            print(f"⚠️  工具调用失败 [{k}]: {msg[:120]}", file=sys.stderr)

    # 2. Cross-domain analysis
    cross = xa.analyze(data)
    verdict = dict(cross["verdict"])
    scores: Dict[str, Any] = {"items": [], "average": None}
    factual_metric_labels = {
        "上游风险评分",
        "对外投资",
        "行政处罚",
        "注册资本",
        "资本实缴率",
        "融资轮次",
        "产线数",
        "普工人数",
        "数据产品账期标签",
        "在招岗位",
        "限制高消费",
        "开庭公告",
        "经营异常",
        "股东数量",
        "成立年限",
    }
    cross["metrics"] = [
        dict(item)
        for item in cross["metrics"]
        if item.get("label") in factual_metric_labels
    ]
    cross["section_specs"] = [
        spec for spec in cross["section_specs"] if spec.get("key") != "se_specialty"
    ]
    cross["section_data"].pop("se_specialty", None)
    cross["insights"] = [
        item
        for item in cross["insights"]
        if "评分" not in str(item) and "观察值" not in str(item)
    ]
    verdict["specialty_average"] = None
    judicial_exposure = bool(
        (_i(_risk(data).get("court_hearings_total")) or 0)
        or (_i(_risk(data).get("restrictions_total")) or 0)
    )
    upstream_level = str(_risk(data).get("level") or "").strip()
    if upstream_level:
        risk_level_display = (
            f"{upstream_level}，另有司法记录需要核实"
            if judicial_exposure and not any(
                token in upstream_level for token in ("高", "严重")
            )
            else upstream_level
        )
    else:
        risk_level_display = (
            "上游未返回风险等级（司法暴露需人工核验）"
            if judicial_exposure
            else "上游未返回风险等级"
        )
    verdict["key_concerns"] = [
        concern
        for concern in verdict.get("key_concerns", [])
        if concern != "供货能力偏弱"
    ]
    # Dual-track risk & certificate expiry analysis (core Wave 3B value layer)
    risk_dual_track: Dict[str, Any] = dict(_risk(data).get("dual_track") or {})
    qual_dom = data.get("qualification") if isinstance(data.get("qualification"), Mapping) else {}
    fac_certs = _factory(data).get("managementSystemCertification") or _factory(data).get("enterpriseCertification")
    cert_expiry: Dict[str, Any] = (
        analyze_certificate_expiry(
            qual_profile=qual_dom.get("profile") if isinstance(qual_dom.get("profile"), Mapping) else {},
            hitech_list=qual_dom.get("hitech_list") or [],
            pollution_list=qual_dom.get("pollution_list") or [],
            enterprise_quals=qual_dom.get("enterprise_quals") or [],
            enterprise_quals_total=_i(qual_dom.get("enterprise_quals_total")),
            factory_certs=fac_certs,
        )
        if (qual_dom or fac_certs)
        else {}
    )

    op_status_txt = str(_pick(identity_base, "经营状态", "operStatus") or "")
    stat_red = any(k in op_status_txt for k in ("注销", "吊销", "清算", "停业"))
    hard_veto_items = list(risk_dual_track.get("hard_veto_items") or [])
    yellow_light_items = list(risk_dual_track.get("yellow_light_items") or [])
    active_hard_labels = [str(it.get("label") or it.get("category") or "") for it in hard_veto_items]
    if stat_red:
        active_hard_labels.insert(0, f"经营状态异常（{op_status_txt}）")

    if not subject_confirmed:
        verdict.update(
            level="主体未确认",
            recommendation="仅作具名检索线索",
            summary="工商名称与统一社会信用代码未同时确认；返回内容不得归属于目标主体，不作供应商准入评级。",
            blockers=[],
            key_concerns=["主体身份未确认"],
        )
    elif active_hard_labels:
        verdict.update(
            level="须暂缓准入",
            recommendation="由法务与采购合规核查",
            blockers=active_hard_labels,
            summary=f"当前存续及近12个月有 {len(active_hard_labels)} 项风险须暂缓准入（{'；'.join(active_hard_labels[:3])}）。交由法务及采购合规核查。",
        )
    elif yellow_light_items:
        y_labels = [str(it.get("label") or it.get("category") or "") for it in yellow_light_items]
        verdict.update(
            level="附条件考察",
            recommendation="核验整改证明，必要时设定供货限额",
            blockers=[],
            key_concerns=y_labels[:4],
            summary=f"公开记录中未发现须暂停准入的事项。当前存续及近12个月有 {len(y_labels)} 项需核验（{'；'.join(y_labels[:2])}）。考察须附整改要求或设定供货限额。",
        )
    else:
        hist_cnt = int(risk_dual_track.get("historical_count") or 0)
        cert_warn_note = (
            f"；另检出证照效期提醒：{cert_expiry.get('warning_headline')}"
            if (cert_expiry and (cert_expiry.get("expiring_90d_count") or cert_expiry.get("expired_unrenewed_count")))
            else ""
        )
        verdict.update(
            level="建议进入现场审核",
            recommendation="安排现场审核并核验续证材料" if cert_warn_note else "安排现场审核并提交采购委员会评审",
            blockers=[],
            summary=(
                f"公开记录中未发现当前或近12个月须暂停准入或附条件考察的事项。12个月以前已结记录共 {hist_cnt} 类，供评审参考{cert_warn_note}。采购委员会结合现场审核结果和加权评分确定供应商。"
            ),
        )
    risk_errors = any(str(key).startswith("risk_") for key in errors)
    evidence_gate = (
        subject_confirmed and xa._risk_evidence_known(data) and not risk_errors
    )
    if not evidence_gate:
        cross["insights"] = (
            []
            if not subject_confirmed
            else [
                item
                for item in cross["insights"]
                if not any(
                    word in str(item.get("feature") or "")
                    for word in ("风险", "司法", "诉讼")
                )
            ]
        )

    # 3. Build core_analysis sections + data
    sections: List[Dict[str, Any]] = []
    core: Dict[str, Any] = {}
    attempted_sections = 0

    def _effective(value: Any) -> bool:
        if value in (None, "", "-", [], {}):
            return False
        if isinstance(value, dict):
            return any(_effective(v) for v in value.values())
        if isinstance(value, list):
            return any(_effective(v) for v in value)
        return True

    def _add(spec: Dict[str, Any], body: Any) -> None:
        nonlocal attempted_sections
        attempted_sections += 1
        key = spec["key"]
        # radar carries its data in the chart spec (indicators/series), not the body
        if spec.get("kind") == "radar":
            sections.append(spec)
            if body:
                core[key] = body
            return
        if _effective(body):
            sections.append(spec)
            core[key] = body

    # 供应商概况（factory profile + base）
    factory_kv = _factory_kv(data)
    base_kv = _base_kv(data)
    profile_kv = {**factory_kv, **base_kv}
    if profile_kv:
        _add(
            {
                "key": "se_profile",
                "title": "供应商概况",
                "kind": "kv",
                "note": "工厂概况 + 工商基础信息",
            },
            profile_kv,
        )

    # 工厂平台字段仅作线索，不能替代经核验的供货能力。
    factory_clues = {
        "工厂规模": _pick(_factory(data), "factoryScale"),
        "产线数": _pick(_factory(data), "assemblyLine"),
        "普工人数": _pick(_factory(data), "boarderStaffNumber"),
        "质检人数": _pick(_factory(data), "inspectionStaffNumber"),
        "主要设备": "、".join(
            str(d)
            for d in (_factory(data).get("mainDeviceList") or [])
            if _effective(d)
        ),
        "管理体系认证": _readable_list(
            _pick(_factory(data), "managementSystemCertification")
        )
        if _pick(_factory(data), "managementSystemCertification")
        else None,
        "月产能": _pick(_factory(data), "monthlyProductionAmountValue_caps"),
        "服务品牌数": _i(_factory(data).get("serviceBrandCount")),
        "主要产品数": _i(_factory(data).get("mainProductCount")),
    }
    capabilities_kv = {
        label: str(value) for label, value in factory_clues.items() if _effective(value)
    }
    _add(
        {
            "key": "se_factory_platform_clues",
            "title": "工厂平台返回线索",
            "kind": "kv",
            "note": "仅列工厂平台实际返回字段；字段归属及产能口径需人工核验，不据此宣称供货能力或产能匹配",
        },
        capabilities_kv,
    )

    # 渠道分析
    channel_kv = _channel_kv(data)
    _add(
        {
            "key": "se_channel",
            "title": "渠道关联搜索事实",
            "kind": "kv",
            "note": "渠道关联搜索/分类统计；与目标法人的关系未逐条确认，不作领先或覆盖能力结论",
        },
        channel_kv,
    )

    # cross-analysis sections (shareholders, investments, specialty matrix)
    for spec in cross["section_specs"]:
        _add(spec, cross["section_data"].get(spec["key"]))

    # risk gauge + risk dimension counts — paired to avoid whitespace
    risk_score = _i(_risk(data).get("score"))
    if risk_score is not None:
        _add(
            {
                "key": "se_risk_gauge",
                "title": "综合风险评分",
                "kind": "gauge",
                "chart": {"value_key": "风险评分", "level_key": "风险等级", "max": 100},
                "note": "评分沿用原始记录，判断风险时还需核对司法记录",
                "pair_with": "se_risk_dims",
            },
            {"风险评分": risk_score, "风险等级": risk_level_display},
        )
    risk_rows = _risk_dim_rows(data)
    _add(
        {
            "key": "se_risk_dims",
            "title": "风险维度统计",
            "kind": "table",
            "note": "各风险维度记录数（供应商合规核查）",
            "columns": [("风险维度", "风险维度"), ("记录数", "记录数")],
        },
        risk_rows,
    )

    # --- 风险案件明细（供应商评估核心：展开具体案件，而非只给数字）---
    hearing_rows = _hearing_rows(data)
    _add(
        {
            "key": "se_hearings",
            "title": "开庭公告明细",
            "kind": "table",
            "note": f"报告总量 {_risk(data).get('court_hearings_total') if _risk(data).get('court_hearings_total') is not None else '未知'} 条（当前展示 {len(hearing_rows)} 条）；保留上游案号/日期/主体用于人工去重，缺少案号或日期的记录无法逐案去重",
            "columns": [
                ("案号", "案号"),
                ("案由", "案由"),
                ("法院", "法院"),
                ("相关主体", "相关主体"),
                ("开庭/发布日期", "开庭/发布日期"),
                ("公告类型", "公告类型"),
                ("去重键状态", "去重键状态"),
            ],
        },
        hearing_rows,
    )

    restriction_rows = _restriction_rows(data)
    _add(
        {
            "key": "se_restrictions",
            "title": "限制高消费明细",
            "kind": "table",
            "note": "限制高消费是供应商评估重大风险信号，需核查执行标的与履行情况",
            "columns": [
                ("案号", "案号"),
                ("执行法院", "执行法院"),
                ("申请执行人", "申请执行人"),
                ("被限制人", "被限制人"),
                ("发布日期", "发布日期"),
            ],
        },
        restriction_rows,
    )

    anomaly_rows = _anomaly_rows(data)
    _add(
        {
            "key": "se_anomalies",
            "title": "经营异常明细",
            "kind": "table",
            "note": "经营异常名录记录（如通过住所无法联系），核查是否已移出",
            "columns": [
                ("列入原因", "列入原因"),
                ("决定机关", "决定机关"),
                ("列入日期", "列入日期"),
                ("移出日期", "移出日期"),
                ("状态", "状态"),
            ],
        },
        anomaly_rows,
    )

    penalty_rows = _penalty_rows(data)
    _add(
        {
            "key": "se_penalties",
            "title": "行政处罚明细",
            "kind": "table",
            "note": "行政处罚记录，核查违法事实与处罚影响",
            "columns": [
                ("处罚类型", "处罚类型"),
                ("处罚内容", "处罚内容"),
                ("决定机关", "决定机关"),
                ("决定日期", "决定日期"),
                ("文号", "文号"),
            ],
        },
        penalty_rows,
    )

    mortgage_rows = _mortgage_rows(data)
    _add(
        {
            "key": "se_mortgages",
            "title": "动产抵押明细",
            "kind": "table",
            "note": "动产抵押反映资产质押状况",
            "columns": [
                ("登记编号", "登记编号"),
                ("抵押权人", "抵押权人"),
                ("金额/期限", "金额/期限"),
                ("状态", "状态"),
                ("登记日期", "登记日期"),
            ],
        },
        mortgage_rows,
    )

    ranking_rows = _ranking_rows(data)
    if ranking_rows:
        _add(
            {
                "key": "se_rankings",
                "title": "权威企业榜单与行业背书",
                "kind": "table",
                "note": f"企业公开上榜记录（累计 {_operation(data).get('rankings_total') or len(ranking_rows)} 项）",
                "columns": [
                    ("榜单名称", "榜单名称"),
                    ("榜单级别", "榜单级别"),
                    ("排名", "排名"),
                    ("发布年份", "发布年份"),
                    ("发布机构", "发布机构"),
                ],
            },
            ranking_rows,
        )

    eq_rows = _enterprise_qual_rows(data)
    if eq_rows:
        _add(
            {
                "key": "se_enterprise_quals",
                "title": "企业专业资质与荣誉认定",
                "kind": "table",
                "note": f"公开企业专业资质清单（总量 {qual_dom.get('enterprise_quals_total') or len(eq_rows)} 项）",
                "columns": [
                    ("资质类别", "资质类别"),
                    ("资质名称", "资质名称"),
                    ("认定级别", "认定级别"),
                    ("发布日期", "发布日期"),
                    ("认定机构", "认定机构"),
                ],
            },
            eq_rows,
        )

    if cert_expiry and cert_expiry.get("cert_records"):
        _add(
            {
                "key": "se_cert_expiry",
                "title": "证照有效期与续证记录",
                "kind": "table",
                "note": f"监测状态：{cert_expiry.get('warning_level', '-')}（{cert_expiry.get('warning_headline', '-')}）",
                "columns": [
                    ("cert_type", "证照类型"),
                    ("cert_id", "证书编号"),
                    ("expire_date", "到期日期"),
                    ("days_display", "剩余/过期"),
                    ("alert_level", "预警判定"),
                ],
            },
            cert_expiry["cert_records"],
        )

    risk_data = _risk(data)
    for ext_key, field_key, ext_title, ext_note in (
        ("se_serious_violations", "serious_violations", "严重违法失信明细", "严重违法失信名录探测记录"),
        ("se_ip_pledge", "ip_pledge", "知识产权出质明细", "知识产权出质登记记录"),
        ("se_tax_arrears", "tax_arrears", "欠税公告明细", "税务欠税公告记录（须核验完税证明）"),
        ("se_bankruptcy", "bankruptcy", "破产重整明细", "破产案件/重整清算公开线索"),
    ):
        ext_rows = [dict(item) for item in (risk_data.get(field_key) or []) if isinstance(item, Mapping)]
        if ext_rows:
            _add({"key": ext_key, "title": ext_title, "kind": "table", "note": ext_note}, ext_rows)

    # operation
    op_kv = _operation_kv(data)
    _add(
        {
            "key": "se_operation",
            "title": "经营规模与资本运作",
            "kind": "kv",
            "note": "人员规模 / 营业额 / 融资 / 上榜记录",
        },
        op_kv,
    )

    # recruitment
    rec_kv = _recruitment_kv(data)
    _add(
        {
            "key": "se_recruitment",
            "title": "招聘公开统计",
            "kind": "kv",
            "note": "招聘平台公开字段事实统计；“当前/近三月”为上游窗口标签，未返回精确观察起止日期，不能单独证明经营动能、产能或履约能力",
        },
        rec_kv,
    )

    # 4. Metrics (凑 4 的倍数)
    metrics: List[Dict[str, Any]] = list(cross["metrics"])
    for item in metrics:
        if item.get("label") == "上游风险评分":
            item["hint"] = "评分沿用原始记录，判断风险时还需核对司法记录"
            if judicial_exposure:
                item.pop("delta", None)
        elif item.get("label") in ("产线数", "普工人数"):
            item["hint"] = "工厂平台实际返回字段；归属及口径待核验"
        elif item.get("label") == "数据产品账期标签":
            item["hint"] = "上游数据产品原始标签；不代表财务稳健或账期可控"
        elif item.get("label") == "在招岗位":
            item["hint"] = "招聘平台公开数量；不代表产能或履约能力"

    # Enrich metrics with Dual-Track Risk, Cert Count, Cert Expiry & Rankings
    if subject_confirmed:
        if risk_dual_track:
            metrics.insert(
                0,
                {
                    "label": "当前及近12个月准入风险",
                    "value": f"{risk_dual_track.get('active_redline_count', 0)} 项",
                    "hint": f"须暂停 {risk_dual_track.get('hard_veto_count', 0)} 项，需核验 {risk_dual_track.get('yellow_light_count', 0)} 项。12个月以前已结记录 {risk_dual_track.get('historical_count', 0)} 类。",
                },
            )
        if cert_expiry.get("total_certificates") is not None:
            metrics.append(
                {
                    "label": "资质认证总数",
                    "value": f"{cert_expiry['total_certificates']} 项",
                    "hint": f"本年新增 {cert_expiry.get('certs_this_year') or 0} 项 ｜ 企业资质 {cert_expiry.get('enterprise_qual_total') or 0} 项",
                }
            )
        if cert_expiry.get("warning_level"):
            metrics.append(
                {
                    "label": "证照到期与续证情况",
                    "value": str(cert_expiry["warning_level"]),
                    "hint": str(cert_expiry.get("warning_headline") or "-"),
                }
            )
        rk_tot = _i(_operation(data).get("rankings_total")) or len(_operation(data).get("rankings") or [])
        if rk_tot > 0:
            metrics.append(
                {
                    "label": "权威上榜记录",
                    "value": f"{rk_tot} 项",
                    "hint": f"代表：{ranking_rows[0]['榜单名称']} #{ranking_rows[0]['排名']}" if ranking_rows else "公开权威榜单收录",
                }
            )
    # 5. Insights (cross-domain first, then can supplement)
    insights: List[Dict[str, Any]] = list(cross["insights"])

    # 6. Representative records (key cross-domain facts for the "Records" section)
    rep_records: List[Dict[str, str]] = []
    invests = _investments(data)
    inv_total = _risk(data).get("investments_total") or len(invests)
    cancelled = [
        i
        for i in invests
        if "注销" in str(_pick(i, "operStatus", "经营状态", "状态") or "")
    ]
    if inv_total:
        rep_records.append(
            {
                "维度": "对外投资",
                "关键记录": f"{inv_total} 家关联企业"
                + (f"（其中 {len(cancelled)} 家已注销）" if cancelled else ""),
            }
        )
    ls = xa._litigation_summary(data)
    if ls["executed"]:
        rep_records.append(
            {"维度": "执行风险", "关键记录": f"被执行记录 {ls['executed']} 条"}
        )
    risk_score = _i(_risk(data).get("score"))
    if risk_score is not None:
        rep_records.append(
            {
                "维度": "风险评级",
                "关键记录": f"上游风险评分 {risk_score}（{risk_level_display}）",
            }
        )
    channel_count = _i(_channel(data).get("channelCount"))
    if channel_count:
        rep_records.append(
            {"维度": "渠道覆盖", "关键记录": f"渠道总数 {channel_count}"}
        )
    assembly_line = _i(_factory(data).get("assemblyLine"))
    if assembly_line:
        rep_records.append({"维度": "产能规模", "关键记录": f"产线数 {assembly_line}"})
    hearing_total = _risk(data).get("court_hearings_total")
    if hearing_total:
        rep_records.append(
            {"维度": "诉讼记录", "关键记录": f"开庭公告 {hearing_total} 条"}
        )
    if not rep_records:
        rep_records.append({"维度": "数据状态", "关键记录": "多维数据覆盖，详见各章节"})

    # 7. Abstract & summary
    n_sources = sum(
        1
        for d in (
            data.get("enterprise"),
            data.get("risk"),
            data.get("operation"),
            data.get("qualification"),
            data.get("channel"),
            data.get("factory"),
            data.get("recruitment"),
        )
        if _effective(d)
    )
    abstract_parts = [
        f"本报告以「{canon}」为评估对象，直接聚合工商、风险、经营、资质、渠道、工厂、招聘 {n_sources} 大业务域多维原始数据，",
    ]
    if verdict["blockers"]:
        abstract_parts.append(
            f"发现 {len(verdict['blockers'])} 项重大风险阻断项：{'、'.join(verdict['blockers'])}。"
        )
    if verdict["key_concerns"]:
        abstract_parts.append(f"需关注：{'、'.join(verdict['key_concerns'][:3])}。")
    abstract_parts.append(verdict["summary"])
    abstract = "".join(abstract_parts)

    if not subject_confirmed:
        sections = []
        core = {}
        metrics = []
        insights = []
        rep_records = [
            {
                "维度": "检索状态",
                "关键记录": "仅形成具名检索线索；工商名称与统一社会信用代码未同时确认，所有返回记录归属待核验",
            }
        ]
        abstract = (
            f"本报告仅记录对关键词「{enterprise}」的具名检索线索。"
            "工商名称与统一社会信用代码未同时确认，返回的风险、投资、经营、渠道、工厂及招聘记录不得归属于目标主体；不作供应商准入评级。"
        )

    # Upstream risk scores may remain as explicitly sourced factual metrics,
    # but must never be promoted into this report's own gauge or "综合" chart.
    gauge_keys = {
        str(section.get("key") or "")
        for section in sections
        if section.get("kind") == "gauge"
    }
    if gauge_keys:
        sections = [section for section in sections if section.get("kind") != "gauge"]
        for key in gauge_keys:
            core.pop(key, None)
        attempted_sections = max(0, attempted_sections - len(gauge_keys))

    # quality report
    populated = sum(
        1
        for s in sections
        if s.get("kind") == "radar" or _effective(core.get(s["key"]))
    )
    quality = {
        "total_sections": attempted_sections,
        "populated_sections": populated,
        "empty_sections": attempted_sections - populated,
        "coverage_pct": round(populated / max(1, attempted_sections) * 100),
        "data_sources": n_sources,
        "cross_insights": len(insights),
    }

    report = {
        "report_type": REPORT_TYPE,
        "title": f"{canon} 供应商评估报告",
        "banner": BANNER,
        "subject": {
            "enterprise": canon,
            "match_raw": enterprise,
            "resolved": subject_confirmed,
            "resolve_reason": subject_reason,
        },
        "abstract": abstract,
        "summary": abstract,
        "executive_summary": [verdict["summary"]]
        + [i["interpretation"] for i in insights[:4]],
        "verdict": verdict,
        "specialty_scores": scores,
        "metrics": metrics,
        "caliber": {
            "match_target": canon,
            "match_type": "供应商准入评估（聚合多业务域：工商/双轨风险/经营榜单/资质证照效期/渠道/工厂/招聘/标讯）",
            "data_scope": f"覆盖 {n_sources} 大业务域公开数据，{len(sections)} 个明细章节，{len(insights)} 条跨维度洞察",
            "products": [
                "企业大数据",
                "企业风险洞察",
                "企业经营分析",
                "企业资质与证照效期",
                "渠道洞察",
                "工厂洞察",
                "招聘大数据",
            ],
            "limit": "未确认主体时所有返回仅为具名检索线索；主体确认后，分别核查当前及近12个月风险与更早的已结记录。工厂产线、证照续期进度和财务承受能力须通过现场审核和查验原件确认。",
        },
        "risk_dual_track": risk_dual_track,
        "cert_expiry": cert_expiry,
        "core_analysis": {**core, "risk_dual_track": risk_dual_track, "cert_expiry": cert_expiry, "sections": sections},
        "representative_records": rep_records,
        "insights": insights,
        "data_source": {
            "mcp_server": "8 MCP（工商/风险/经营/资质/渠道/工厂/招聘/标讯）",
            "mcp_servers": [
                "enterprise-mcp-server",
                "enterprise-risk-mcp-server",
                "enterprise-operation-mcp-server",
                "qualification-mcp-server",
                "factory-channel-mcp-server",
                "factory-insight-mcp-server",
                "recruitment-mcp-server",
                "bidding-mcp-server",
            ],
            "mode": source_mode,
            "dry_run": dry_run,
            "generated_at": dt.datetime.now()
            .astimezone()
            .isoformat(timespec="seconds"),
            "quality_report": quality,
            "tool_errors": list(errors.keys()) if errors else [],
        },
    }
    if meta.get("source") == "live":
        from common import attach_pagination

        report = attach_pagination(report, meta.get("pagination_payloads") or {})
        call_usage = meta.get("call_usage")
        if isinstance(call_usage, dict) and call_usage:
            report["data_source"]["call_usage"] = call_usage
        pending_sources = meta.get("billing_unconfirmed_sources")
        if pending_sources:
            report["data_source"]["billing_status"] = "unconfirmed"
            report["data_source"]["billing_unconfirmed_sources"] = pending_sources
            report["caliber"]["limit"] += "部分来源的查询计费状态待确认，已保留取得的记录。"
        if max_pages is not None:
            report["caliber"]["limit"] += f"每项明细最多采集 {max_pages} 页。"
        report["caliber"]["limit"] += "各项明细的采集量及披露总量见分页统计。"
        for note in (meta.get("schema_limited") or {}).values():
            report["caliber"]["limit"] += note
    reviewed = apply_content_review(report, evidence)
    clean_peers = [str(p or "").strip() for p in peer_suppliers if str(p or "").strip()]
    if clean_peers:
        reviewed.setdefault("subject", {})["peer_suppliers"] = clean_peers
    if buyer_company:
        reviewed.setdefault("subject", {})["buyer_company"] = buyer_company
    dossier = build_supplier_scorecard_model(reviewed, dry_run=dry_run)
    # In dry-run sample mode, propagate sample dual-track & cert expiry to top-level payload
    if dry_run and not reviewed.get("risk_dual_track") and dossier.get("risk_dual_track"):
        reviewed["risk_dual_track"] = dossier["risk_dual_track"]
        reviewed.setdefault("core_analysis", {})["risk_dual_track"] = dossier["risk_dual_track"]
    if dry_run and not reviewed.get("cert_expiry") and dossier.get("cert_expiry"):
        reviewed["cert_expiry"] = dossier["cert_expiry"]
        reviewed.setdefault("core_analysis", {})["cert_expiry"] = dossier["cert_expiry"]

    probe_res: Optional[Dict[str, Any]] = None
    peer_benchmarks: List[Dict[str, Any]] = []
    if (not dry_run) and deep_probe and probe_top > 0 and subject_confirmed:
        probe_res = probe_supplier_deep(
            canon,
            buyer_company=buyer_company,
            peer_suppliers=clean_peers,
            investments=_investments(data),
            max_entities=probe_top,
            primary_qual=qual_dom,
        )
        peer_benchmarks = list((probe_res or {}).get("peer_benchmarks") or [])
    elif (not dry_run) and clean_peers and subject_confirmed:
        peer_benchmarks = probe_peer_benchmarks(canon, clean_peers)

    reviewed.setdefault("core_analysis", {})["supplier_scorecard"] = dossier
    sup_f = build_supplier_forensics(
        dossier,
        report=reviewed,
        probe_result=probe_res,
        buyer_company=buyer_company,
        dry_run=dry_run,
    )
    sup_f["deep_probe_enabled"] = bool(deep_probe)
    sup_f["buyer_conflict_enabled"] = bool(buyer_company or dry_run)
    if not deep_probe:
        sup_f["conflict_and_collusion"] = []
        sup_f["subsidiary_contagion"] = []
        sup_f["qual_summary"] = {}
        sup_f["bidding_summary"] = {}
        if isinstance(sup_f.get("summary_kpis"), dict):
            sup_f["summary_kpis"]["conflict_links"] = 0
            sup_f["summary_kpis"]["probed_entities"] = 0
            sup_f["summary_kpis"]["contagion_alerts"] = 0
            sup_f["summary_kpis"]["bid_records"] = 0
            sup_f["summary_kpis"]["hitech_certs"] = 0
    reviewed["core_analysis"]["supplier_forensics"] = sup_f

    peer_comparison = build_peer_comparison_table(
        dossier,
        sup_f,
        reviewed,
        peer_benchmarks=peer_benchmarks,
        peer_suppliers=clean_peers,
        dry_run=dry_run,
    )
    if peer_comparison:
        dossier["peer_comparison"] = peer_comparison
        reviewed["core_analysis"]["peer_comparison"] = peer_comparison

    reviewed.setdefault("data_source", {})["enabled_modules"] = {
        "deep_probe_enabled": bool(deep_probe),
        "buyer_conflict_enabled": bool(buyer_company or dry_run),
        "peer_comparison_enabled": bool(peer_comparison),
    }
    paged_scanned = sum(
        int((p.get("_pagination") or {}).get("rows_scanned") or 0)
        for p in (meta.get("pagination_payloads") or {}).values()
        if isinstance(p, Mapping)
    )
    core_list_cnt = sum(
        len(v) for k, v in core.items()
        if k != "sections" and isinstance(v, list)
    )
    raw_cnt = max(core_list_cnt, paged_scanned) + int((probe_res or {}).get("probed_entities") or 0) + int(((probe_res or {}).get("bidding_summary") or {}).get("bid_count") or 0)
    reviewed["data_source"]["data_hygiene"] = {
        "raw_records": raw_cnt,
        "summary_text": f"供应商多域原始数据已执行主体归一、列表去重、双轨风险时效切分及证照效期核查（累计核查明细记录 {raw_cnt} 条）。",
    }
    result = synthesize_supplier_conclusions(reviewed)
    repair_fusion_caliber(result)
    return result
