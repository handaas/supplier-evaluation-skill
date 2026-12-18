#!/usr/bin/env python3
"""Supplier-evaluation MCP orchestration: tool plan + multi-source collection + normalization.

Selects high-value tools across 6 MCP servers, tuned for supplier/partner evaluation:

  enterprise  : base_info / holders / investments / key persons
  risk        : score / litigation / hearings / penalties / anomalies /
                consumption-restrictions / chattel-mortgage
  operation   : business-scale / financing / company-trends / rankings
  channel     : channel_analysis / channel_search (渠道分析)
  factory     : factory_profile / factory_capabilities / factory_product_stats
  recruitment : trend / employer-profile (扩张活力)

Two collection modes:
  * live  — connect to the 6 MCP servers via MultiMcpClient (richest data)
  * cache — read pre-existing atomic report JSONs (reports_探迹/) for dry-run

Both normalize into the SAME unified structure consumed by cross_analysis.
"""

from __future__ import annotations

import asyncio
import copy
import json
import pathlib
from typing import Any, Dict, List, Mapping, Optional

from common import adaptive_tail_pages, billing_unconfirmed, collect_detail_pages
from multi_mcp_client import MultiMcpClient, MultiMcpError

# Live detail interfaces traversed against their upstream total. Only tools
# whose input schema accepts pageIndex/pageSize AND that return a detail
# resultList+total are listed here; stats/summary, profile, fuzzy-resolution
# and single-shot interfaces stay one call.
#   key (from build_mcp_calls) -> safe interface label
PAGED_DETAIL_TOOLS: Dict[str, str] = {
    "risk_hearings": "开庭公告明细",
    "risk_announcements": "法院公告明细",
    "risk_restrictions": "限制高消费明细",
    "op_rankings": "企业上榜榜单明细",
    "channel_search": "渠道明细",
    "qual_hitech": "高新技术企业认证明细",
    "qual_pollution": "排污许可证明细",
    "qual_enterprise": "企业专业资质明细",
}

# Upstream pageSize hard caps enforced per tool before any paginated call.
PAGE_SIZE_CAPS: Dict[str, int] = {
    "operation_insight_enterprise_rankings": 10,
    "qualification_bigdata_enterprise_qualifications": 10,
    "factory_insight_enterprise_qualifications": 10,
    "qualification_bigdata_hitech_enterprise_cert": 10,
    "qualification_bigdata_pollution_permit": 10,
}

# Detail-list interfaces that return resultList+total but whose tool input
# schema accepts only ``keyword`` (no pageIndex/pageSize). They stay a single
# call; when upstream total exceeds the rows returned we disclose the gap so
# consumers know the collection cannot be completed.
SCHEMA_LIMITED_DETAIL: Dict[str, str] = {
    "ent_invest": "对外投资明细",
    "ent_person": "主要人员明细",
}

# The first detail page also discovers the upstream total.
DEFAULT_DETAIL_MAX_PAGES = 5


def _canonical_request_key(domain: str, tool: str, arguments: Mapping[str, Any]) -> str:
    """Canonical identity for a paid request so identical calls are never repaid."""
    return json.dumps(
        [domain, tool, dict(arguments)], sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )

# --------------------------------------------------------------------------- #
# Generic extractors
# --------------------------------------------------------------------------- #


def _is_api_error(value: Any) -> bool:
    """Return True for protocol/tool/upstream failures, never for empty data."""
    markers = (
        "接口调用失败",
        "查询失败",
        "状态码：4",
        "状态码：5",
        "error executing tool",
        "unknown tool",
        "validation error",
        "signature",
        "credential",
        "unauthorized",
        "forbidden",
    )
    if value is None:
        return False
    if isinstance(value, str):
        return any(m in value.lower() for m in markers)
    if isinstance(value, dict):
        if (
            value.get("_error")
            or value.get("isError") is True
            or value.get("is_error") is True
        ):
            return True
        code = value.get("code")
        if code not in (None, 0, "0", 200, "200"):
            return True
        return any(_is_api_error(v) for v in value.values())
    if isinstance(value, list):
        return any(_is_api_error(v) for v in value)
    return False


def _first_list(value: Any) -> List[Any]:
    if _is_api_error(value):
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in (
            "resultList",
            "list",
            "items",
            "data",
            "holderList",
            "stockHolderList",
            "fpFinancingList",
            "tpQualificationList",
            "punishmentList",
            "anomalyList",
            "mortgageInfoList",
            "brDetailList",
            "pledgePatentList",
            "tmTypeList",
            "tmStatusList",
            "winbidStatList",
            "winbidAreaStat",
            "tenderStatList",
            "sentimentLabelList",
        ):
            if isinstance(value.get(key), list):
                return value[key]
    return []


def _tool_errors(raw: Mapping[str, Any]) -> Dict[str, str]:
    errors: Dict[str, str] = {}
    for key, value in raw.items():
        if str(key).startswith("_"):
            continue
        pending = billing_unconfirmed(value)
        if pending:
            errors[str(key)] = pending["_error"]
        elif _is_api_error(value):
            errors[str(key)] = "工具调用失败"
    return errors


def _safe_total(value: Any) -> Optional[int]:
    if isinstance(value, dict):
        if _is_api_error(value):
            return None
        for key in ("total", "mortgageCount", "brCount", "punishmentCount", "anomalyCount", "pledgePatentCount"):
            t = value.get(key)
            if t is not None:
                try:
                    return int(t)
                except (TypeError, ValueError):
                    continue
    return None


def _text(value: Any, limit: int = 0) -> str:
    if value is None:
        return ""
    t = (
        json.dumps(value, ensure_ascii=False)
        if isinstance(value, (dict, list))
        else str(value)
    )
    t = " ".join(t.split())
    return (t[: limit - 1].rstrip() + "…") if (limit and len(t) > limit) else t


def _int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> Optional[float]:
    try:
        return float(str(value).replace(",", "").replace("万", "").replace("亿", ""))
    except (TypeError, ValueError):
        return None


def _amount(value: Any) -> str:
    """Parse a HandaaS amount field into readable text.

    Accepts: {"coinType":"人民币","value":2e9} | 20000 | "100万" | "人民币 100万"
    """
    if value in (None, "", "-"):
        return "-"
    if isinstance(value, dict):
        val = value.get("value")
        coin = value.get("coinType") or value.get("currency") or ""
        if val is None:
            return "-"
        try:
            fv = float(val)
        except (TypeError, ValueError):
            return f"{coin} {val}".strip()
        if fv >= 1e8:
            return f"{coin} {fv / 1e8:.2f}亿".strip()
        if fv >= 1e4:
            return f"{coin} {fv / 1e4:.0f}万".strip()
        return f"{coin} {fv:.0f}".strip()
    return str(value)


def _industry_text(value: Any) -> str:
    """Flatten a nested industry dict into '一级/二级/三级' text."""
    if not isinstance(value, dict):
        return str(value) if value else "-"
    parts = []
    for k in ("firstIndustry", "secondIndustry", "thirdIndustry", "fourthIndustry"):
        v = value.get(k)
        if v and str(v) not in parts:
            parts.append(str(v))
    return " / ".join(parts) if parts else "-"


def _amount_num(value: Any) -> Optional[float]:
    """Extract the numeric value from a HandaaS amount field."""
    if isinstance(value, dict):
        return _float(value.get("value"))
    return _float(value)


def _kv_addr(value: Any) -> str:
    """Extract address string from a nested addressValue dict."""
    if isinstance(value, dict):
        return str(value.get("value") or value.get("address") or "-")
    return str(value) if value else ""


# --------------------------------------------------------------------------- #
# Live collection: MCP tool plan
# --------------------------------------------------------------------------- #
def build_mcp_calls(
    enterprise: str, keyword_type: str
) -> List[tuple[str, str, str, Dict[str, Any]]]:
    """Return [(key, domain, tool, args), ...] for all supplier-evaluation tools."""
    ent_kw: Dict[str, Any] = {"keyword": enterprise}
    mk_kw: Dict[str, Any] = {"matchKeyword": enterprise, "keywordType": keyword_type}
    return [
        # --- enterprise (工商) ---
        ("ent_base", "enterprise", "enterprise_get_enterprise_base_info", ent_kw),
        ("ent_holder", "enterprise", "enterprise_get_enterprise_holder_info", ent_kw),
        ("ent_invest", "enterprise", "enterprise_get_enterprise_invest_info", ent_kw),
        (
            "ent_person",
            "enterprise",
            "enterprise_get_enterprise_main_person_info",
            ent_kw,
        ),
        # --- risk (风险) ---
        ("risk_score", "risk", "enterprise_risk_insight_score", mk_kw),
        ("risk_litigation", "risk", "risk_insight_litigation_risk_profile", mk_kw),
        (
            "risk_hearings",
            "risk",
            "risk_insight_court_hearings",
            {**mk_kw, "pageSize": 50},
        ),
        (
            "risk_announcements",
            "risk",
            "risk_insight_court_announcements",
            {**mk_kw, "pageSize": 50},
        ),
        ("risk_penalties", "risk", "risk_insight_penalties", mk_kw),
        ("risk_anomalies", "risk", "risk_insight_business_anomalies", mk_kw),
        (
            "risk_restrictions",
            "risk",
            "risk_insight_consumption_restrictions",
            {**mk_kw, "pageSize": 50},
        ),
        ("risk_mortgage", "risk", "risk_insight_chattel_mortgage", mk_kw),
        # --- operation (经营) ---
        ("op_scale", "operation", "operation_insight_business_scale", mk_kw),
        ("op_financing", "operation", "operation_insight_financing_info", mk_kw),
        ("op_trends", "operation", "operation_insight_company_trends", mk_kw),
        (
            "op_rankings",
            "operation",
            "operation_insight_enterprise_rankings",
            {**mk_kw, "pageSize": 10},
        ),
        # --- qualification (资质与证照效期，pageSize <= 10) ---
        (
            "qual_profile",
            "qualification",
            "qualification_bigdata_qualification_certificate_profile",
            mk_kw,
        ),
        (
            "qual_hitech",
            "qualification",
            "qualification_bigdata_hitech_enterprise_cert",
            {**mk_kw, "pageSize": 10},
        ),
        (
            "qual_pollution",
            "qualification",
            "qualification_bigdata_pollution_permit",
            {**mk_kw, "pageSize": 10},
        ),
        (
            "qual_enterprise",
            "qualification",
            "qualification_bigdata_enterprise_qualifications",
            {**mk_kw, "pageSize": 10},
        ),
        # --- channel (渠道) ---
        ("channel_analysis", "channel", "channel_insight_channel_analysis", mk_kw),
        (
            "channel_search",
            "channel",
            "channel_insight_channel_search",
            {
                "matchKeyword": enterprise if keyword_type == "name" else "",
                "keywordType": "综合搜索",
                "pageSize": 50,
            },
        ),
        # --- factory (工厂) ---
        ("factory_profile", "factory", "factory_insight_factory_profile", mk_kw),
        (
            "factory_capabilities",
            "factory",
            "factory_insight_factory_capabilities",
            mk_kw,
        ),
        (
            "factory_product_stats",
            "factory",
            "factory_insight_factory_product_stats",
            mk_kw,
        ),
        # --- recruitment (招聘/扩张活跃度) ---
        ("rec_profile", "recruitment", "recruitment_employer_profile", mk_kw),
    ]


_ENTERPRISE_SUFFIXES = (
    "公司",
    "集团",
    "有限",
    "院",
    "厂",
    "中心",
    "事务所",
    "合作社",
    "合伙",
)


def is_full_name(raw: str) -> bool:
    return any(s in (raw or "") for s in _ENTERPRISE_SUFFIXES)


async def resolve_enterprise(client: MultiMcpClient, keyword: str, *, call: Any = None) -> Dict[str, Any]:
    """Resolve a keyword to a canonical enterprise name via enterprise MCP fuzzy search."""
    keyword = (keyword or "").strip()
    if not keyword:
        return {"keyword": "", "enterprise": "", "resolved": False}
    if is_full_name(keyword):
        return {
            "keyword": keyword,
            "enterprise": keyword,
            "resolved": True,
            "reason": "视为企业全称",
        }
    fuzzy = await (call or client.call)(
        "enterprise",
        "enterprise_get_keyword_search",
        {"matchKeyword": keyword, "pageSize": 5},
    )
    pending = billing_unconfirmed(fuzzy)
    if pending:
        raise ValueError(pending["_error"])
    candidates = [
        str(rec.get("name") or "").strip()
        for rec in _first_list(fuzzy)
        if isinstance(rec, dict) and str(rec.get("name") or "").strip()
    ]
    exact = next((name for name in candidates if name == keyword), None)
    if exact:
        return {
            "keyword": keyword,
            "enterprise": exact,
            "resolved": True,
            "reason": "精确名称命中",
        }
    if len(candidates) == 1:
        return {
            "keyword": keyword,
            "enterprise": candidates[0],
            "resolved": True,
            "reason": "唯一候选补全",
        }
    reason = (
        "模糊查询存在多个候选，未自动确认主体"
        if candidates
        else "模糊查询未命中，停止后续查询"
    )
    return {
        "keyword": keyword,
        "enterprise": keyword,
        "resolved": False,
        "reason": reason,
        "candidates": candidates,
    }


async def _collect_live(
    enterprise: str, keyword_type: str, *, detail_max_pages: Optional[int] = None
) -> Dict[str, Any]:
    """Connect to 6 MCP servers, resolve name, fan out all tool calls with
    bounded total-driven pagination for detail-list interfaces.

    An explicit detail_max_pages is a hard per-interface cap. Without it,
    the default budget can grow within the configured limit for a stable tail.
    """
    budget = detail_max_pages if detail_max_pages is not None else DEFAULT_DETAIL_MAX_PAGES
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 1:
        raise ValueError("detail_max_pages 必须为正整数或 None")
    tail_pages = adaptive_tail_pages() if detail_max_pages is None else 0
    loop = asyncio.get_running_loop()
    async with MultiMcpClient() as client:

        # Client-scoped request reuse: identical domain+tool+params within this
        # task share ONE in-flight awaitable (failures included) and are never
        # repaid. Lives and dies with this client/task; no persistent cache.
        inflight: Dict[str, asyncio.Future] = {}
        executed = 0
        reused = 0

        async def _call_once(domain: str, tool: str, arguments: Dict[str, Any]) -> Any:
            nonlocal executed, reused
            key = _canonical_request_key(domain, tool, arguments)
            existing = inflight.get(key)
            if existing is not None:
                reused += 1
                return copy.deepcopy(await asyncio.shield(existing))
            task = asyncio.ensure_future(client.call(domain, tool, arguments))
            inflight[key] = task
            executed += 1
            return copy.deepcopy(await task)
        if keyword_type == "name":
            resolved = await resolve_enterprise(client, enterprise, call=_call_once)
        else:
            resolved = {"keyword": enterprise, "enterprise": enterprise,
                        "resolved": bool(enterprise.strip()), "reason": "使用显式企业标识"}
        if not resolved.get("resolved"):
            candidates = "；".join(resolved.get("candidates") or [])
            detail = f"候选企业：{candidates}。" if candidates else "请核对企业查询工具状态与输入。"
            raise ValueError("企业主体未唯一确认，已停止后续付费查询；请确认企业全称或明确企业标识。" + detail)
        canon = resolved["enterprise"] or enterprise
        calls = build_mcp_calls(canon, keyword_type)
        paged = [c for c in calls if c[0] in PAGED_DETAIL_TOOLS]
        plain = [c for c in calls if c[0] not in PAGED_DETAIL_TOOLS]

        needed: List[str] = []
        for _k, domain, _t, _a in calls:
            if domain not in needed:
                needed.append(domain)
        await client.warmup(needed)

        async def _one(key: str, domain: str, tool: str, args: Dict[str, Any]) -> tuple[str, Any]:
            return key, await _call_once(domain, tool, args)

        raw: Dict[str, Any] = {}
        tasks = [asyncio.ensure_future(_one(k, d, t, a)) for k, d, t, a in plain]
        for coro in asyncio.as_completed(tasks):
            try:
                key, value = await coro
                raw[key] = value
            except Exception as exc:  # last-resort isolation, mirrors call_many
                raw[f"_task_error_{len(raw)}"] = {"_error": str(exc)}

        pagination_payloads: Dict[str, Any] = {}
        for key, domain, tool, args in paged:
            label = PAGED_DETAIL_TOOLS[key]
            safe_args = dict(args)
            if key == "channel_search":
                base_payload = raw.get("ent_base")
                base = base_payload.get("base_info") if isinstance(base_payload, dict) else None
                company_name = base.get("name") if isinstance(base, dict) else None
                if isinstance(company_name, str) and company_name.strip() not in ("", "-"):
                    safe_args["matchKeyword"] = company_name.strip()
                if not safe_args["matchKeyword"]:
                    continue
            cap = PAGE_SIZE_CAPS.get(tool)
            if cap is not None and isinstance(safe_args.get("pageSize"), int):
                safe_args["pageSize"] = min(safe_args["pageSize"], cap)

            def _sync_call(_tool: str, _arguments: Dict[str, Any], _dom: str = domain) -> Any:
                future = asyncio.run_coroutine_threadsafe(
                    _call_once(_dom, _tool, _arguments), loop
                )
                return future.result()

            collected = await asyncio.to_thread(
                collect_detail_pages,
                _sync_call, tool, safe_args,
                get_rows=_first_list,
                get_total=lambda payload: payload.get("total") if isinstance(payload, dict) else None,
                is_error=_is_api_error,
                max_pages=budget,
                tail_pages=tail_pages,
            )
            raw[key] = collected
            pagination_payloads[label] = collected
        schema_limited: Dict[str, str] = {}
        for key, label in SCHEMA_LIMITED_DETAIL.items():
            payload = raw.get(key)
            total = _safe_total(payload)
            rows = _first_list(payload)
            if total is not None and total > len(rows):
                schema_limited[label] = (
                    f"{label}工具参数不含分页（仅 keyword），上游 total={total}、"
                    f"实际取得 {len(rows)} 条，其余 {total - len(rows)} 条无法遍历，采集不完整。"
                )

        # Runtime-discovered extended risk probes (serious violations, IP pledge, tax arrears, bankruptcy)
        list_tools_fn = getattr(client, "list_tools", None)
        avail_risk: set[str] = set()
        if callable(list_tools_fn):
            try:
                listed = await list_tools_fn("risk")
                t_items = listed.get("tools", []) if isinstance(listed, dict) else (listed if isinstance(listed, list) else [])
                for item in t_items:
                    if isinstance(item, dict) and item.get("name"):
                        avail_risk.add(str(item["name"]))
            except Exception:
                avail_risk = set()
        ext_mk = {"matchKeyword": canon, "keywordType": keyword_type}
        if "risk_insight_serious_violations" in avail_risk:
            raw["ext_risk_serious"] = await _call_once("risk", "risk_insight_serious_violations", ext_mk)
        if "risk_insight_intellectual_property_pledge" in avail_risk:
            raw["ext_risk_ip_pledge"] = await _call_once("risk", "risk_insight_intellectual_property_pledge", ext_mk)
        if "risk_insight_bankruptcy" in avail_risk:
            raw["ext_risk_bankruptcy"] = await _call_once("risk", "risk_insight_bankruptcy", ext_mk)
        if "risk_insight_tax_arrears" in avail_risk:
            def _sync_tax_call(_tool: str, _arguments: Dict[str, Any]) -> Any:
                future = asyncio.run_coroutine_threadsafe(_call_once("risk", _tool, _arguments), loop)
                return future.result()
            tax_collected = await asyncio.to_thread(
                collect_detail_pages,
                _sync_tax_call,
                "risk_insight_tax_arrears",
                {**ext_mk, "pageSize": 50},
                get_rows=_first_list,
                get_total=lambda payload: payload.get("total") if isinstance(payload, dict) else None,
                is_error=_is_api_error,
                max_pages=budget,
                tail_pages=tail_pages,
            )
            raw["ext_risk_tax_arrears"] = tax_collected
            pagination_payloads["欠税公告明细"] = tax_collected
    raw["_resolved"] = resolved
    if pagination_payloads:
        raw["_pagination_payloads"] = pagination_payloads
    if schema_limited:
        raw["_schema_limited"] = schema_limited
    raw["_detail_max_pages"] = detail_max_pages
    raw["_call_usage"] = {
        "executed_requests": executed,
        "reused_requests": reused,
        "scope": "current_task_client_lifecycle",
    }
    return normalize_mcp(raw)


# --------------------------------------------------------------------------- #
# Cache collection: read pre-existing atomic report JSONs (dry-run)
# --------------------------------------------------------------------------- #
def _metric_value(report: Mapping[str, Any], label: str) -> Optional[str]:
    for m in report.get("metrics", []):
        if isinstance(m, dict) and label in str(m.get("label", "")):
            return str(m.get("value", ""))
    return None


def _metric_int(report: Mapping[str, Any], label: str) -> Optional[int]:
    v = _metric_value(report, label)
    return _int(v.replace(",", "").replace("万", "").replace("%", "")) if v else None


def _collect_cache(skills_root: str, enterprise: str) -> Dict[str, Any]:
    """Load atomic report JSONs from reports_探迹/ and normalize."""
    root = pathlib.Path(skills_root)
    reports_dir = root / "reports_探迹"
    if not reports_dir.exists():
        # fall back to each atomic skill's output/ sample
        return normalize_reports({}, enterprise, resolved=False)
    reports: Dict[str, Any] = {}
    for p in sorted(reports_dir.glob("*.json")):
        try:
            reports[p.stem] = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return normalize_reports(reports, enterprise)


# --------------------------------------------------------------------------- #
# Normalization — both modes produce THIS structure
# --------------------------------------------------------------------------- #
def normalize_mcp(raw: Mapping[str, Any]) -> Dict[str, Any]:
    """Normalize live MCP results into the unified cross-analysis structure."""
    resolved = raw.get("_resolved") or {}
    errors = _tool_errors(raw)
    pending_sources = sorted(
        str(key) for key, value in raw.items()
        if not str(key).startswith("_") and billing_unconfirmed(value)
    )

    # --- enterprise ---
    base_raw = raw.get("ent_base") or {}
    bi = base_raw.get("base_info") if isinstance(base_raw, dict) else {}
    if not isinstance(bi, dict):
        bi = {}
    base = {
        "企业名称": bi.get("name") or "-",
        "统一社会信用代码": bi.get("socialCreditCode") or bi.get("orgCode") or "-",
        "法定代表人": bi.get("legalRepresentative") or "-",
        "企业类型": bi.get("enterpriseType") or "-",
        "行业": _industry_text(bi.get("industry")),
        "注册资本": _amount(bi.get("regCapital")),
        "实缴资本": _amount(bi.get("realCapital") or bi.get("payAmountCount")),
        "成立日期": str(bi.get("foundTime") or "-"),
        "经营状态": bi.get("operStatus") or "-",
        "注册地址": bi.get("address") or _kv_addr(bi.get("addressValue")) or "-",
        "经营范围": _text(bi.get("business") or bi.get("businessScope"), limit=400)
        or "-",
    }
    # 实缴率：若实缴与注册资本都可量化则计算
    reg_v = _amount_num(bi.get("regCapital"))
    paid_v = _amount_num(bi.get("realCapital") or bi.get("payAmountCount"))
    if reg_v and paid_v is not None and reg_v > 0:
        base["资本实缴率"] = f"{paid_v / reg_v * 100:.1f}%"
    holders = _first_list(raw.get("ent_holder"))
    investments = _first_list(raw.get("ent_invest"))
    investments_total = _safe_total(raw.get("ent_invest")) or len(investments)
    persons = _first_list(raw.get("ent_person"))

    # --- risk ---
    rs = raw.get("risk_score") or {}
    rl = raw.get("risk_litigation") or {}
    rl = rl if isinstance(rl, dict) else {}
    # litigation: live MCP returns caKaitingList/caLiAnList etc. + summary fields
    hearings_list = _first_list(raw.get("risk_hearings"))
    hearings_total = _safe_total(raw.get("risk_hearings"))
    if hearings_total is None:
        hearings_total = _int(rl.get("caKaitingTotal")) or len(hearings_list)
    announcements_raw = raw.get("risk_announcements") or {}
    if isinstance(announcements_raw, dict) and announcements_raw.get("text") == "查询数据为空":
        announcements_list = []
        announcements_total = 0
    else:
        announcements_list = [
            r for r in _first_list(announcements_raw)
            if isinstance(r, dict) and r.get("text") != "查询数据为空"
        ]
        announcements_total = _safe_total(announcements_raw)
        if announcements_total is None:
            announcements_total = _int(rl.get("caTotal")) or len(announcements_list)
    # penalties: MCP wraps records in {punishmentCount, punishmentList:[...]}
    penalties_raw = raw.get("risk_penalties") or {}
    if isinstance(penalties_raw, dict) and isinstance(
        penalties_raw.get("punishmentList"), list
    ):
        penalties_count = _int(penalties_raw.get("punishmentCount"))
        penalties_list = [
            r
            for r in penalties_raw["punishmentList"]
            if isinstance(r, dict) and r.get("text") != "查询数据为空"
        ]
        penalties_total = penalties_count or len(penalties_list)
    else:
        penalties_list = [
            r
            for r in _first_list(penalties_raw)
            if isinstance(r, dict) and r.get("text") != "查询数据为空"
        ]
        penalties_total = _safe_total(penalties_raw) or len(penalties_list)
    # anomalies: MCP may nest {anomalyList:[...], anomalyCount} OR return {text:"查询数据为空"}
    anomalies_raw_raw = raw.get("risk_anomalies") or {}
    if (
        isinstance(anomalies_raw_raw, dict)
        and anomalies_raw_raw.get("text") == "查询数据为空"
    ):
        anomalies_list = []
    elif isinstance(anomalies_raw_raw, dict) and isinstance(
        anomalies_raw_raw.get("anomalyList"), list
    ):
        anomalies_list = [
            a for a in anomalies_raw_raw["anomalyList"] if isinstance(a, dict)
        ]
    else:
        anomalies_list = [
            a
            for a in _first_list(anomalies_raw_raw)
            if isinstance(a, dict) and a.get("text") != "查询数据为空"
        ]
    # restrictions: filter "查询数据为空"
    restrictions_raw = raw.get("risk_restrictions") or {}
    if (
        isinstance(restrictions_raw, dict)
        and restrictions_raw.get("text") == "查询数据为空"
    ):
        restrictions_list = []
        restrictions_total = 0
    else:
        restrictions_list = [
            r
            for r in _first_list(restrictions_raw)
            if isinstance(r, dict) and r.get("text") != "查询数据为空"
        ]
        restrictions_total = _safe_total(restrictions_raw) or len(restrictions_list)
    # mortgages: filter "查询数据为空"
    mortgages_raw = raw.get("risk_mortgage") or {}
    if isinstance(mortgages_raw, dict) and mortgages_raw.get("text") == "查询数据为空":
        mortgages_list = []
        mortgages_total = 0
    else:
        mortgages_list = [
            r
            for r in _first_list(mortgages_raw)
            if isinstance(r, dict) and r.get("text") != "查询数据为空"
        ]
        mortgages_total = _safe_total(mortgages_raw) or len(mortgages_list)
    # litigation summary: prefer MCP total over list length
    hearings_n = hearings_total
    ed_total = _int(rl.get("edTotal") or rl.get("dishonestCount")) or 0
    enf_total = _int(rl.get("enforcementTotal") or rl.get("zhixingCount")) or 0
    jd_total = _int(rl.get("jdTotal")) or 0
    ca_total = _int(rl.get("caTotal")) or announcements_total
    lim_total = max(restrictions_total, _int(rl.get("limitedTotal") or rl.get("limitHighCount")) or 0)
    restrictions_total = lim_total
    litigation = {
        "case_count": hearings_n or None,
        "as_defendant": _int(rl.get("asDefendantCount")),
        "as_plaintiff": _int(rl.get("asPlaintiffCount")),
        "recent_count": _int(rl.get("recentCaseCount")),
        "total_amount": _float(rl.get("totalAmount")),
        "hearings_count": hearings_n or None,
        "开庭公告数": hearings_n,
        "裁判文书数": jd_total,
        "法院公告数": ca_total,
        "被执行人记录数": enf_total,
        "限制高消费数": lim_total,
        "失信被执行人数": ed_total,
    }
    def _clean_list(node: Any) -> tuple[List[Any], int]:
        if isinstance(node, dict) and node.get("text") == "查询数据为空":
            return [], 0
        rows = [
            r for r in _first_list(node)
            if isinstance(r, dict) and r.get("text") != "查询数据为空"
        ]
        tot = _safe_total(node)
        return rows, tot if tot is not None else len(rows)

    serious_list, serious_total = _clean_list(raw.get("ext_risk_serious"))
    ip_pledge_list, ip_pledge_total = _clean_list(raw.get("ext_risk_ip_pledge"))
    tax_list, tax_total = _clean_list(raw.get("ext_risk_tax_arrears"))
    bankruptcy_list, bankruptcy_total = _clean_list(raw.get("ext_risk_bankruptcy"))

    import risk_time_split as _rts
    risk_dual_track = _rts.analyze_risk_bundle_dual(
        litigation_profile=rl,
        penalties=raw.get("risk_penalties"),
        anomalies=raw.get("risk_anomalies"),
        serious_violations=raw.get("ext_risk_serious"),
        consumption_restrictions=raw.get("risk_restrictions"),
        tax_arrears=raw.get("ext_risk_tax_arrears"),
        court_hearings=raw.get("risk_hearings"),
        court_announcements=raw.get("risk_announcements"),
        bankruptcy=raw.get("ext_risk_bankruptcy"),
        chattel_mortgage=raw.get("risk_mortgage"),
        ip_pledge=raw.get("ext_risk_ip_pledge"),
    )

    risk = {
        "_evidence_known": any(
            (
                (
                    isinstance(rs, dict)
                    and any(
                        rs.get(key) is not None
                        for key in (
                            "risk_score",
                            "riskScore",
                            "risk_level",
                            "riskLevel",
                        )
                    )
                ),
                bool(rl and not _is_api_error(rl)),
                _safe_total(raw.get("risk_hearings")) is not None,
                bool(hearings_list),
                _int(penalties_raw.get("punishmentCount")) is not None
                if isinstance(penalties_raw, dict)
                else False,
                bool(penalties_list),
                _int(anomalies_raw_raw.get("anomalyCount")) is not None
                if isinstance(anomalies_raw_raw, dict)
                else False,
                bool(anomalies_list),
                _safe_total(restrictions_raw) is not None,
                bool(restrictions_list),
            )
        ),
        "score": _int(rs["risk_score"])
        if isinstance(rs, dict) and rs.get("risk_score") is not None
        else (_int(rs.get("riskScore")) if isinstance(rs, dict) else None),
        "level": (
            rs["risk_level"]
            if isinstance(rs, dict) and rs.get("risk_level")
            else (rs.get("riskLevel") if isinstance(rs, dict) else None)
        ),
        "credit_level": None,
        "oper_level": None,
        "litigation_level": None,
        "litigation": litigation,
        "litigation_profile_raw": rl,
        "court_hearings": hearings_list,
        "court_hearings_total": hearings_total,
        "court_announcements": announcements_list,
        "court_announcements_total": announcements_total,
        "judgments_total": jd_total,
        "enforcement_total": enf_total,
        "dishonest_total": ed_total,
        "penalties": penalties_list,
        "penalties_total": penalties_total,
        "anomalies": anomalies_list,
        "anomalies_total": len(anomalies_list),
        "restrictions": restrictions_list,
        "restrictions_total": restrictions_total,
        "mortgages": mortgages_list,
        "mortgages_total": mortgages_total,
        "serious_violations": serious_list,
        "serious_violations_total": serious_total,
        "ip_pledge": ip_pledge_list,
        "ip_pledge_total": ip_pledge_total,
        "tax_arrears": tax_list,
        "tax_arrears_total": tax_total,
        "bankruptcy": bankruptcy_list,
        "bankruptcy_total": bankruptcy_total,
        "investments_total": investments_total,
        "dual_track": risk_dual_track,
    }

    # --- operation ---
    os_ = raw.get("op_scale") or {}
    of = raw.get("op_financing") or {}
    ot = raw.get("op_trends") or {}
    rankings_rows, rankings_total = _clean_list(raw.get("op_rankings"))
    operation = {
        "scale": {
            "staff": os_.get("enterpriseScale") if isinstance(os_, dict) else None,
            "turnover": os_.get("annualTurnover") if isinstance(os_, dict) else None,
        },
        "financing_count": _int(of.get("fpFinancingCount"))
        if isinstance(of, dict)
        else None,
        "financing_list": _first_list(of.get("fpFinancingList"))
        if isinstance(of, dict)
        else [],
        "trends": ot if isinstance(ot, dict) else {},
        "rankings": rankings_rows,
        "rankings_total": rankings_total,
    }

    # --- qualification (资质与证照效期) ---
    qp_raw = raw.get("qual_profile") or {}
    qp = qp_raw if isinstance(qp_raw, dict) and qp_raw.get("text") != "查询数据为空" and not _is_api_error(qp_raw) else {}
    q_ht_rows, q_ht_total = _clean_list(raw.get("qual_hitech"))
    q_pol_rows, q_pol_total = _clean_list(raw.get("qual_pollution"))
    q_eq_rows, q_eq_total = _clean_list(raw.get("qual_enterprise"))
    qualification = {
        "profile": qp,
        "certificate_count": _int(qp.get("certificateCount") or qp.get("total") or qp.get("certCount") or qp.get("qualCount")),
        "cert_number_this_year": _int(qp.get("certNumberThisYear")),
        "cert_type_list": list(qp.get("certTypeList") or []) if isinstance(qp.get("certTypeList"), list) else [],
        "cert_first_publish_time": qp.get("certFirstPublishTime"),
        "cert_last_publish_time": qp.get("certLastPublishTime"),
        "hitech_list": q_ht_rows,
        "hitech_total": q_ht_total,
        "pollution_list": q_pol_rows,
        "pollution_total": q_pol_total,
        "enterprise_quals": q_eq_rows,
        "enterprise_quals_total": q_eq_total,
    }

    # --- channel (渠道分析) ---
    chan_raw = raw.get("channel_analysis") or {}
    channel_analysis = (
        chan_raw if isinstance(chan_raw, dict) and chan_raw.get("text") != "查询数据为空" else {}
    )
    channel_search = [
        c for c in _first_list(raw.get("channel_search"))
        if isinstance(c, dict) and c.get("text") != "查询数据为空"
    ]
    channel = {
        "channelCount": _int(channel_analysis.get("channelCount")),
        "supplierCount": _int(channel_analysis.get("supplierCount")),
        "peerAvgChannelCount": _int(channel_analysis.get("peerAvgChannelCount")),
        "channelRank": _int(channel_analysis.get("channelRank")),
        "topChannelType": channel_analysis.get("topChannelType"),
        "channelGrowthRate": channel_analysis.get("channelGrowthRate"),
        "financialStat": channel_analysis.get("financialStat")
        if isinstance(channel_analysis.get("financialStat"), dict)
        else {},
        "salesStat": channel_analysis.get("salesStat")
        if isinstance(channel_analysis.get("salesStat"), dict)
        else {},
        "search_list": channel_search,
        "search_total": _safe_total(raw.get("channel_search")) or len(channel_search),
    }

    # --- factory (工厂洞察) ---
    fp = raw.get("factory_profile") or {}
    if isinstance(fp, dict) and fp.get("text") == "查询数据为空":
        factory_profile = {}
        factory_capabilities = {}
        factory_product_stats = {}
    else:
        factory_profile = fp if isinstance(fp, dict) else {}
        fc = raw.get("factory_capabilities") or {}
        factory_capabilities = fc if isinstance(fc, dict) else {}
        fps = raw.get("factory_product_stats") or {}
        factory_product_stats = fps if isinstance(fps, dict) else {}

    factory = {
        # factory_profile 字段
        "factoryName": factory_profile.get("name"),
        "factoryNameId": factory_profile.get("nameId"),
        "factoryScale": factory_profile.get("factoryScale"),
        "factoryAddress": factory_profile.get("factoryAddress"),
        "regCapital": factory_profile.get("regCapital"),
        "monthlyProductionAmountValue": factory_profile.get(
            "monthlyProductionAmountValue"
        ),
        "accountPeriodRisk": factory_profile.get("accountPeriodRisk"),
        "factoryTypeList": _first_list(factory_profile.get("factoryTypeList")),
        # factory_capabilities 字段
        "assemblyLine": factory_capabilities.get("assemblyLine"),
        "boarderStaffNumber": factory_capabilities.get("boarderStaffNumber"),
        "inspectionStaffNumber": factory_capabilities.get("inspectionStaffNumber"),
        "mainDeviceList": _first_list(factory_capabilities.get("mainDeviceList")),
        "managementSystemCertification": factory_capabilities.get(
            "managementSystemCertification"
        ),
        "enterpriseCertification": _first_list(
            factory_capabilities.get("enterpriseCertification")
        ),
        "companyTechnicList": _first_list(
            factory_capabilities.get("companyTechnicList")
        ),
        "monthlyProductionAmountValue_caps": factory_capabilities.get(
            "monthlyProductionAmountValue"
        ),
        # factory_product_stats 字段
        "serviceBrandCount": _int(factory_product_stats.get("serviceBrandCount")),
        "mainProductCount": _int(factory_product_stats.get("mainProductCount")),
        "tagNames": _first_list(factory_product_stats.get("tagNames")),
        "productCategoriesStatInfo": _first_list(
            factory_product_stats.get("productCategoriesStatInfo")
        ),
    }

    # --- recruitment ---
    rp = raw.get("rec_profile") or {}
    recruitment = {
        "current": _int(rp.get("recruitingCurrentCount"))
        if isinstance(rp, dict)
        else None,
        "last_3m": _int(rp.get("recruitingLastThreeMonthCount"))
        if isinstance(rp, dict)
        else None,
        "avg_salary": rp.get("recruitingAvgWorkingSalary")
        if isinstance(rp, dict)
        else None,
        "welfare": _first_list(rp.get("recruitingWelfareList") or rp.get("welfareList"))
        if isinstance(rp, dict)
        else [],
    }

    return _wrap(
        resolved,
        errors,
        "live",
        enterprise=resolved.get("enterprise", ""),
        base=base,
        holders=holders,
        investments=investments,
        persons=persons,
        risk=risk,
        operation=operation,
        qualification=qualification,
        channel=channel,
        factory=factory,
        recruitment=recruitment,
        pagination_payloads=raw.get("_pagination_payloads") or {},
        schema_limited=raw.get("_schema_limited") or {},
        detail_max_pages=raw.get("_detail_max_pages"),
        billing_unconfirmed_sources=pending_sources,
        call_usage=raw.get("_call_usage") or {},
    )


def normalize_reports(
    reports: Mapping[str, Any], enterprise: str, *, resolved: bool = True
) -> Dict[str, Any]:
    """Normalize cached atomic report JSONs into the unified structure (dry-run)."""
    er = reports.get("enterprise-report", {}) if isinstance(reports, dict) else {}
    rr = reports.get("enterprise-risk-report", {}) if isinstance(reports, dict) else {}
    opr = (
        reports.get("enterprise-operation-report", {})
        if isinstance(reports, dict)
        else {}
    )
    # supplier 评估场景没有专利，但有 channel 和 factory
    # 缓存模式下，channel/factory 数据可能缺失，先置空
    ch = reports.get("factory-channel-report", {}) if isinstance(reports, dict) else {}
    fi = reports.get("factory-insight-report", {}) if isinstance(reports, dict) else {}
    recr = reports.get("recruitment-report", {}) if isinstance(reports, dict) else {}

    def _ca(report: Mapping[str, Any]) -> Mapping[str, Any]:
        return report.get("core_analysis", {}) if isinstance(report, dict) else {}

    # enterprise
    ec = _ca(er)
    base = (
        _kv_to_dict(ec.get("enterprise_base"))
        if isinstance(ec.get("enterprise_base"), list)
        else (ec.get("enterprise_base") or {})
    )
    # 补充 metrics 里的资本充实性字段（enterprise_base KV 可能不含实缴率）
    for mlabel, bkey in [
        ("资本实缴率", "资本实缴率"),
        ("注册资本", "注册资本"),
        ("实缴资本", "实缴资本"),
    ]:
        mv = _metric_value(er, mlabel)
        if mv and not base.get(bkey):
            base[bkey] = mv
    holders = ec.get("holders") or []
    investments = ec.get("investments") or []
    persons = ec.get("key_persons") or []

    # risk
    rc = _ca(rr)
    risk = {
        "score": _metric_int(rr, "风险评分"),
        "level": _metric_value(rr, "风险等级"),
        "credit_level": None,
        "oper_level": None,
        "litigation_level": None,
        "litigation": _kv_to_dict(rc.get("litigation_overview")),
        "court_hearings": rc.get("court_hearings") or [],
        "penalties": rc.get("penalties") or [],
        "anomalies": rc.get("business_anomalies") or [],
        "restrictions": rc.get("consumption_restrictions") or [],
        "mortgages": rc.get("chattel_mortgage") or [],
        "investments_total": None,  # 缓存模式下从 enterprise-report 补充
    }

    # 补充 investments_total
    risk["investments_total"] = len(investments)

    # operation
    opc = _ca(opr)
    operation = {
        "scale": _kv_to_dict(opc.get("business_scale")),
        "financing_count": _metric_int(opr, "融资次数"),
        "financing_list": opc.get("financing_info") or [],
        "trends": _kv_to_dict(opc.get("company_trends")),
        "rankings": opc.get("enterprise_rankings") or [],
    }

    # channel (缓存模式尝试从 factory-channel-report 读取)
    channel = {
        "channelCount": _metric_int(ch, "渠道总数"),
        "supplierCount": _metric_int(ch, "供应商数"),
        "peerAvgChannelCount": _metric_int(ch, "同行平均渠道数"),
        "channelRank": None,
        "topChannelType": None,
        "channelGrowthRate": None,
        "search_list": [],
        "search_total": None,
    }

    # factory (缓存模式尝试从 factory-insight-report 读取)
    fic = _ca(fi)
    factory = {
        "factoryScale": _pick(fic, "工厂规模", "factoryScale"),
        "factoryAddress": _pick(fic, "工厂地址", "factoryAddress"),
        "regCapital": _pick(fic, "注册资本", "regCapital"),
        "monthlyProductionAmountValue": _pick(
            fic, "月产能", "monthlyProductionAmountValue"
        ),
        "accountPeriodRisk": _pick(fic, "账期风险", "accountPeriodRisk"),
        "factoryTypeList": _first_list(_pick(fic, "工厂类型", "factoryTypeList")),
        "assemblyLine": _pick(fic, "产线数", "assemblyLine"),
        "boarderStaffNumber": _pick(fic, "普工人数", "boarderStaffNumber"),
        "inspectionStaffNumber": _pick(fic, "质检人数", "inspectionStaffNumber"),
        "mainDeviceList": _first_list(_pick(fic, "主要设备", "mainDeviceList")),
        "managementSystemCertification": _pick(
            fic, "管理体系认证", "managementSystemCertification"
        ),
        "monthlyProductionAmountValue_caps": _pick(
            fic, "月产能_2", "monthlyProductionAmountValue"
        ),
        "serviceBrandCount": _metric_int(fi, "服务品牌数"),
        "mainProductCount": _metric_int(fi, "主要产品数"),
        "tagNames": _first_list(_pick(fic, "产品标签", "tagNames")),
        "productCategoriesStatInfo": _first_list(
            _pick(fic, "产品分类统计", "productCategoriesStatInfo")
        ),
    }

    # recruitment
    recc = _ca(recr)
    recruitment = {
        "current": _metric_int(recr, "当前招聘人数"),
        "last_3m": _metric_int(recr, "近三月招聘人数"),
        "avg_salary": _metric_value(recr, "平均薪酬"),
        "welfare": recc.get("benefit_tags") or [],
    }

    resolved_meta = {
        "keyword": enterprise,
        "enterprise": enterprise,
        "resolved": resolved,
        "reason": "缓存报告（dry-run）" if not resolved else "已有报告",
    }
    return _wrap(
        resolved_meta,
        {},
        "cache",
        enterprise=enterprise,
        base=base,
        holders=holders,
        investments=investments,
        persons=persons,
        risk=risk,
        operation=operation,
        qualification={},
        channel=channel,
        factory=factory,
        recruitment=recruitment,
    )


def _kv_to_dict(value: Any) -> Dict[str, Any]:
    """Convert a [{字段/名称, 内容/值}] KV list (report style) to a plain dict."""
    out: Dict[str, Any] = {}
    if isinstance(value, list):
        for row in value:
            if isinstance(row, dict):
                k = (
                    row.get("字段")
                    or row.get("名称")
                    or row.get("指标")
                    or row.get("维度")
                    or ""
                )
                v = (
                    row.get("内容")
                    or row.get("值")
                    or row.get("数量")
                    or row.get("占比")
                    or row.get("值/说明")
                    or ""
                )
                if k:
                    out[str(k)] = v
    elif isinstance(value, dict):
        out = dict(value)
    return out


def _pick(d: Any, *keys: str) -> Any:
    """Tolerant field extractor."""
    if not isinstance(d, dict):
        return None
    for k in keys:
        v = d.get(k)
        if v not in (None, "", "-", []):
            return v
    return None


def _wrap(
    resolved: Mapping[str, Any], errors: Mapping[str, Any], source: str, **domain: Any
) -> Dict[str, Any]:
    enterprise = domain.pop("enterprise", resolved.get("enterprise", ""))
    pagination_payloads = domain.pop("pagination_payloads", {})
    schema_limited = domain.pop("schema_limited", {})
    detail_max_pages = domain.pop("detail_max_pages", None)
    call_usage = domain.pop("call_usage", {})
    pending_sources = domain.pop("billing_unconfirmed_sources", [])
    return {
        "_meta": {
            "enterprise": enterprise,
            "resolved": dict(resolved),
            "source": source,  # "live" | "cache"
            "errors": dict(errors),
            "pagination_payloads": dict(pagination_payloads),
            "schema_limited": dict(schema_limited),
            "detail_max_pages": detail_max_pages,
            "call_usage": dict(call_usage),
            **({"billing_unconfirmed_sources": list(pending_sources)} if pending_sources else {}),
        },
        "enterprise": {
            "base": domain.get("base", {}),
            "holders": domain.get("holders", []),
            "investments": domain.get("investments", []),
            "persons": domain.get("persons", []),
        },
        "risk": domain.get("risk", {}),
        "operation": domain.get("operation", {}),
        "qualification": domain.get("qualification", {}),
        "channel": domain.get("channel", {}),
        "factory": domain.get("factory", {}),
        "recruitment": domain.get("recruitment", {}),
    }


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #
def collect_direct(
    enterprise: str, keyword_type: str, *, dry_run: bool, skills_root: str,
    detail_max_pages: Optional[int] = None,
) -> Dict[str, Any]:
    """Collect multi-source data: live MCP (default) or cached reports (dry-run).

    An explicit detail_max_pages caps each paginated interface in live mode.
    An omitted cap allows extra pages when the source can be covered within the configured budget.
    """
    if dry_run:
        return _collect_cache(skills_root, enterprise)
    try:
        return asyncio.run(_collect_live(enterprise, keyword_type, detail_max_pages=detail_max_pages))
    except MultiMcpError as exc:
        # No MCP connection available — gracefully degrade to cached reports.
        print(
            f"⚠️  MCP 连接不可用 ({exc})，回退到缓存报告模式",
            file=__import__("sys").stderr,
        )
        return _collect_cache(skills_root, enterprise)
