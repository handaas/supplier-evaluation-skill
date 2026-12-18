#!/usr/bin/env python3
"""Multi-MCP client: connects to several HandaaS MCP servers simultaneously.

The supplier-evaluation scenario needs cross-domain data from 6 MCP servers:
  enterprise / enterprise-risk / enterprise-operation / factory-channel /
  factory-insight / recruitment.

This client opens ONE persistent session per server and reuses it across all
tool calls, avoiding the cost of booting each server repeatedly. It mirrors the
atomic skills' transport conventions (streamable-http remote preferred, stdio
local fallback) and never prints secrets — credentials live in each server's
own .env (injected by scripts/mcp_server_wrapper.py).

Usage (from compose layer)::

    async with MultiMcpClient() as client:
        score = await client.call("risk", "enterprise_risk_insight_score", {...})
        base  = await client.call("enterprise", "enterprise_get_enterprise_base_info", {...})
"""
from __future__ import annotations

import asyncio
import contextlib
import os
import threading
import time
import pathlib
import sys
from typing import Any, Dict, Optional, Sequence
from common import billing_unconfirmed

from mcp_server_wrapper import local_stdio_env

# --------------------------------------------------------------------------- #
# Server registry: scenario domain key -> upstream MCP server directory
# --------------------------------------------------------------------------- #
SERVER_REGISTRY: Dict[str, str] = {
    "enterprise": "enterprise-mcp-server",
    "risk": "enterprise-risk-mcp-server",
    "operation": "enterprise-operation-mcp-server",
    "channel": "factory-channel-mcp-server",
    "factory": "factory-insight-mcp-server",
    "recruitment": "recruitment-mcp-server",
    "bidding": "bidding-mcp-server",
    "qualification": "qualification-mcp-server",
}

# Per-domain remote-URL env var (falls back to the shared HANDAAS_MCP_URL).
REMOTE_URL_ENV: Dict[str, str] = {
    "enterprise": "ENTERPRISE_MCP_URL",
    "risk": "ENTERPRISE_RISK_MCP_URL",
    "operation": "ENTERPRISE_OPERATION_MCP_URL",
    "channel": "FACTORY_CHANNEL_MCP_URL",
    "factory": "FACTORY_INSIGHT_MCP_URL",
    "recruitment": "RECRUITMENT_MCP_URL",
    "bidding": "BIDDING_MCP_URL",
    "qualification": "QUALIFICATION_MCP_URL",
}


# Skill-level MCP token (shared across all domains in this skill)
SKILL_MCP_TOKEN = "SUPPLIER_EVALUATION_MCP_TOKEN"
class MultiMcpError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# Transport resolution
# --------------------------------------------------------------------------- #

def _make_sse_safe_http_client(httpx_mod: Any, **kwargs: Any) -> Any:
    """Create an httpx.AsyncClient whose SSE aiter_lines splits ONLY on CR/LF (immune to U+2028/U+2029)."""
    class _SseSafeAsyncClient(httpx_mod.AsyncClient):
        async def send(self, request: Any, *args: Any, **send_kwargs: Any) -> Any:
            resp = await super().send(request, *args, **send_kwargs)
            ctype = (resp.headers.get("content-type") or "").lower()
            if "text/event-stream" in ctype:
                orig_aiter_text = resp.aiter_text

                async def _safe_aiter_lines():
                    buf = ""
                    async for chunk in orig_aiter_text():
                        buf += chunk
                        start = 0
                        i = 0
                        n = len(buf)
                        while i < n:
                            ch = buf[i]
                            if ch == "\n":
                                yield buf[start:i]
                                i += 1
                                start = i
                            elif ch == "\r":
                                if i + 1 < n:
                                    yield buf[start:i]
                                    i += 2 if buf[i + 1] == "\n" else 1
                                    start = i
                                else:
                                    break
                            else:
                                i += 1
                        buf = buf[start:]
                    if buf:
                        yield buf.rstrip("\r")

                resp.aiter_lines = _safe_aiter_lines  # type: ignore[assignment]
            return resp

    return _SseSafeAsyncClient(**kwargs)


def _env(*names: str) -> Optional[str]:
    for name in names:
        val = os.environ.get(name)
        if val and val.strip():
            return val.strip()
    return None


def _is_placeholder(value: str) -> bool:
    text = (value or "").strip().lower()
    return not text or "your_" in text or "example" in text or text in {"todo", "xxx"}


def resolve_server_path(server_dir: str) -> Optional[pathlib.Path]:
    """Locate the upstream server.py for stdio bootstrap."""
    candidates: list[pathlib.Path] = []
    root = _env("HANDAAS_MCP_SERVER_ROOT")
    if root:
        candidates.append(pathlib.Path(root).expanduser() / server_dir / "server" / "mcp_server.py")
    here = pathlib.Path(__file__).resolve()
    for parent in [here.parents[2], pathlib.Path.cwd(), pathlib.Path.cwd().parent, pathlib.Path.home() / "Project"]:
        candidates.append(parent / "handaas-mcp-server" / server_dir / "server" / "mcp_server.py")
    for c in candidates:
        if c and c.exists():
            return c.resolve()
    return None


def get_connection(domain: str) -> Dict[str, Any]:
    """Return how we connect to one domain's MCP (remote preferred)."""
    url = _env(REMOTE_URL_ENV.get(domain, ""), "HANDAAS_MCP_URL")
    if url and not _is_placeholder(url):
        token = _env(REMOTE_URL_ENV.get(domain, "").replace("_MCP_URL", "_MCP_TOKEN"), SKILL_MCP_TOKEN) or ""
        return {"mode": "remote", "url": url, "token": token}
    server_dir = SERVER_REGISTRY.get(domain, "")
    local_path = resolve_server_path(server_dir) if server_dir else None
    if local_path:
        return {"mode": "local", "server_path": str(local_path)}
    return {}


# --------------------------------------------------------------------------- #
# Result extraction (mirrors atomic skills' mcp_client.py)
# --------------------------------------------------------------------------- #
def _plain(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", by_alias=True)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _extract_tool_result(value: Any) -> Any:
    plain = _plain(value)
    pending = billing_unconfirmed(plain)
    if pending:
        return pending
    if isinstance(plain, dict):
        # MCP CallToolResult.isError is authoritative. Preserve it before
        # decoding content so tool-level failures cannot masquerade as data.
        if plain.get("isError") is True or plain.get("is_error") is True:
            content = plain.get("content")
            message = "MCP tool returned an error"
            if isinstance(content, list):
                texts = [str(item.get("text") or "") for item in content
                         if isinstance(item, dict) and item.get("type") == "text"]
                if any(texts):
                    message = " ".join(texts).strip()
            return {"_error": message}
        structured = plain.get("structuredContent") or plain.get("structured_content")
        if structured is not None:
            if isinstance(structured, dict) and set(structured.keys()) == {"result"}:
                return structured["result"]
            return structured
        content = plain.get("content")
        if isinstance(content, list) and content:
            texts = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    texts.append(str(item.get("text") or ""))
            text = "\n".join(texts).strip()
            if text:
                try:
                    return __import__("json").loads(text)
                except Exception:
                    return {"text": text}
    return plain


# --------------------------------------------------------------------------- #
# Multi-server session manager
# --------------------------------------------------------------------------- #
def _sys_exec() -> str:
    return os.environ.get("HANDAAS_MCP_PYTHON") or sys.executable or "python3"


TOOL_PRODUCT_IDS: Dict[str, tuple[str, ...]] = {
    "advanced_filter_get_enterprise_count": ("690342962e32082a0cfd003a",),
    "advanced_filter_get_enterprise_list": ("690367b52e32082a0cfd00ba",),
    "bid_bigdata_bid_search": ("66bf124bf134a4c21b4fc34c",),
    "bid_bigdata_bid_win_stats": ("6707813f7427e966078e391d",),
    "bid_bigdata_bidding_detail": ("66bf124bf134a4c21b4fc367",),
    "bid_bigdata_bidding_info": ("66bf124bf134a4c21b4fc2fa",),
    "bid_bigdata_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "bid_bigdata_planned_projects": ("66f3d8c064bd2be52d68a134",),
    "bid_bigdata_potential_opportunities": ("66d5b7e1537c3f61d646c4d8",),
    "bid_bigdata_procurement_stats": ("6725e5b9ba65854594baebbc",),
    "bid_bigdata_purchase_detail": ("66d5b7e1537c3f61d646c59a",),
    "bid_bigdata_purchase_search": ("66d5b7e1537c3f61d646c588",),
    "bid_bigdata_tender_stats": ("6707813f7427e966078e392f",),
    "building_bigdata_building_basic_info": ("6786528b1677add9f93435b4",),
    "building_bigdata_building_electronic_fence": ("6786528b1677add9f93435ea",),
    "building_bigdata_building_query": ("6786528b1677add9f93435db",),
    "building_bigdata_building_yearbook": ("6786528b1677add9f93435d2",),
    "building_bigdata_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "building_bigdata_office_address_details": ("6786528b1677add9f934358f",),
    "building_bigdata_office_address_stats": ("6786528b1677add9f934359d",),
    "building_bigdata_offsite_office": ("6858d2f89ae50a5069dfe24c",),
    "building_bigdata_potential_relocation": ("6858f58f7f2b43f4f50bc94f",),
    "building_bigdata_resident_distribution_stats": ("6786528b1677add9f93435a4",),
    "building_bigdata_resident_enterprise_details": ("6786528b1677add9f9343582",),
    "building_bigdata_resident_type_stats": ("6786528b1677add9f93435ab",),
    "channel_insight_business_relation_graph": ("66bf124bf134a4c21b4fc30b",),
    "channel_insight_channel_analysis": ("66f3d8bf64bd2be52d68a0fe",),
    "channel_insight_channel_search": ("66b71b498dd25dbfbe8b0acd",),
    "channel_insight_enterprise_customers": ("66bf124bf134a4c21b4fc2da",),
    "channel_insight_enterprise_suppliers": ("66bf124bf134a4c21b4fc2b8",),
    "channel_insight_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "cloudmigration_cloud_assets": ("6704f43fa9a1ec205f429e05",),
    "cloudmigration_domain_info": ("66a0f258ce3408eb23b56706",),
    "cloudmigration_enterprise_app_list": ("66c702b725f04ab44cd24c53",),
    "cloudmigration_enterprise_ip_list": ("66bf124af134a4c21b4fc2b1",),
    "cloudmigration_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "cloudmigration_ssl_cert_chain": ("6a3e3a83a0fe581b9d344cfb",),
    "cloudmigration_website_tech_metrics": ("66c33eff3c0917a9a02febd4",),
    "customs_bigdata_export_order_regions": ("66aa4eac4bb1f40b86c46ea0",),
    "customs_bigdata_export_product_trends": ("66c9a953268e9d7292c1a919",),
    "customs_bigdata_export_recruitment_profile": ("66d5b7e0537c3f61d646c346",),
    "customs_bigdata_export_trends": ("66aa4eac4bb1f40b86c46eab",),
    "customs_bigdata_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "customs_bigdata_import_trends": ("6ad04825d15738f4b10f929f",),
    "customs_bigdata_overseas_buyer_search": ("66d5b7e0537c3f61d646c4be",),
    "customs_bigdata_overseas_certifications": ("66c9a953268e9d7292c1a96e",),
    "enterprise_get_actual_controller": ("669fa54f750987876317b308",),
    "enterprise_get_enterprise_base_info": ("66dbccbec7a7e3460f5e613f", "6682b0b370f56cb7d77701e0", "669e531ce1fd7bff82321d8d",),
    "enterprise_get_enterprise_branch_info": ("669fa757c629692bdb8d80b7",),
    "enterprise_get_enterprise_holder_info": ("66b485eadaf8c77fb249a441",),
    "enterprise_get_enterprise_invest_info": ("669e5ee54efb02e6f96c7c9c",),
    "enterprise_get_enterprise_main_person_info": ("669fa60021b2cee211ad3ef2",),
    "enterprise_get_four_level_graph": ("66b0a51fce5e524754b85009",),
    "enterprise_get_keyword_search": ("675cea1f0e009a9ea37edaa1",),
    "enterprise_risk_insight_score": ("68fb5d6c5e8fca298e2b1c7f",),
    "estore_bigdata_cumulative_sales": ("684ad781d4819127431fa016",),
    "estore_bigdata_ecommerce_product_profile": ("66c33eff3c0917a9a02feba8",),
    "estore_bigdata_ecommerce_store_info": ("66a34ccedbee527b7a831c98",),
    "estore_bigdata_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "estore_bigdata_global_online_store_profile": ("66d5b7df537c3f61d646c327",),
    "estore_bigdata_independent_site_detail": ("670781407427e966078e3b28",),
    "exhibition_bigdata_exhibition_exhibitors": ("66a2684651cde0f1e3aeff5a",),
    "exhibition_bigdata_exhibition_participation": ("66a26918ff3066996ecc6471",),
    "exhibition_bigdata_exhibition_search": ("66a0f6ca477cbe5f7605973f",),
    "exhibition_bigdata_exhibition_venue_search": ("66e2d2ca428a1f4cd69c1083",),
    "exhibition_bigdata_exhibitor_search": ("66d5b7e0537c3f61d646c473",),
    "exhibition_bigdata_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "exhibition_bigdata_similar_exhibitions": ("66d5b7e1537c3f61d646c510",),
    "factory_insight_factory_capabilities": ("66aa4eac4bb1f40b86c46ee6",),
    "factory_insight_factory_info": ("66aa4eac4bb1f40b86c46ebd",),
    "factory_insight_factory_product_stats": ("6725e5b9ba65854594baebd2",),
    "factory_insight_factory_profile": ("66aa4eac4bb1f40b86c46f0b",),
    "factory_insight_factory_search": ("66aa4eac4bb1f40b86c46efe",),
    "factory_insight_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "goods_brand": ("66c702b725f04ab44cd24d5e", "66d5b7e1537c3f61d646c573",),
    "goods_channel": ("66c702b725f04ab44cd24c83", "672b3125338beb3ec2f5dc43",),
    "goods_enterprise_products": ("6a62157cb050fd2d69e9f7ff", "66c33eff3c0917a9a02feb9d",),
    "goods_enterprise_search": ("675cea1f0e009a9ea37edaa1",),
    "goods_overseas_store_products": ("66d5b7e0537c3f61d646c496",),
    "goods_search": ("66c9a954268e9d7292c1a9ab", "6a609f509d30d4fcc00ccff5",),
    "information_company_news": ("66b485eadaf8c77fb249a455",),
    "information_enterprise_search": ("675cea1f0e009a9ea37edaa1",),
    "information_industry_news": ("6a60928a935bb6a5c6bbd68f",),
    "information_monitor": ("66b338e274bf098447db7efd", "66b485eadaf8c77fb249a455",),
    "information_search": ("6a60928a935bb6a5c6bbd68f",),
    "information_topic": ("6a60928a935bb6a5c6bbd68f",),
    "news_bigdata_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "news_bigdata_news_list": ("66b485eadaf8c77fb249a455",),
    "news_bigdata_news_stats": ("66b338e274bf098447db7efd",),
    "operation_insight_brand_profile": ("66c33eff3c0917a9a02feb80",),
    "operation_insight_business_scale": ("67189489ae286373219cdd32",),
    "operation_insight_company_trends": ("67f3af2fac893a1d33dadebe",),
    "operation_insight_enterprise_rankings": ("67f3be85ac893a1d33dadfbf",),
    "operation_insight_financing_info": ("66a0f56efc5601eba12cc2e3",),
    "operation_insight_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "operation_insight_news_sentiment_stats": ("66b338e274bf098447db7efd",),
    "operation_insight_product_tags": ("66c33eff3c0917a9a02feb6f",),
    "operation_insight_similar_projects": ("66b0a51fce5e524754b8502d",),
    "operation_insight_tax_qualifications": ("66a0f66a5646e2b0fc8ae758",),
    "patent_bigdata_fee_info": ("66d5b7df537c3f61d646c21c",),
    "patent_bigdata_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "patent_bigdata_patent_search": ("66b338e274bf098447db7f37",),
    "patent_bigdata_patent_stats": ("66d5b7df537c3f61d646c230",),
    "patent_bigdata_pledge_info": ("66d5b7e0537c3f61d646c37d",),
    "patent_bigdata_rejection_info": ("66d5b7df537c3f61d646c26f",),
    "patent_bigdata_transfer_info": ("66d5b7df537c3f61d646c25b",),
    "policy_bigdata_approved_project_list": ("66c702b725f04ab44cd24c8f",),
    "policy_bigdata_approved_project_stats": ("66c702b725f04ab44cd24c9c",),
    "policy_bigdata_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "policy_bigdata_policy_info": ("66c702b725f04ab44cd24cd6",),
    "policy_bigdata_policy_search": ("66c702b725f04ab44cd24ceb",),
    "policy_bigdata_tech_project_search": ("66e2d2ca428a1f4cd69c10db",),
    "qualification_bigdata_administrative_licenses": ("669fb610a32fff27615b0c03",),
    "qualification_bigdata_enterprise_qualifications": ("67f3b410ac893a1d33dadef5",),
    "qualification_bigdata_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "qualification_bigdata_hitech_enterprise_cert": ("669f8ec259dda752d9799950",),
    "qualification_bigdata_honor_qualifications": ("66b71b498dd25dbfbe8b0a9f",),
    "qualification_bigdata_pollution_permit": ("669fb43c20af1f9f069fd234",),
    "qualification_bigdata_qualification_certificate_profile": ("66a24df68912d491d34ab0a1",),
    "recruitment_business_scale": ("67189489ae286373219cdd32",),
    "recruitment_demand_analysis": ("66b338e274bf098447db7f09", "66b338e274bf098447db7f1b",),
    "recruitment_employer_profile": ("66b338e274bf098447db7f1b",),
    "recruitment_enterprise_search": ("675cea1f0e009a9ea37edaa1",),
    "recruitment_job_search": ("66b338e274bf098447db7f09",),
    "recruitment_salary": ("66b338e274bf098447db7f09",),
    "recruitment_social_security_info": ("66a25a5fc9953b6f556f310c",),
    "recruitment_trend": ("66b338e274bf098447db7f1b",),
    "risk_insight_bankruptcy": ("66a0e1672a48e767de32be6a",),
    "risk_insight_business_anomalies": ("66a248f381d41651f2689d95",),
    "risk_insight_chattel_mortgage": ("66a0e19aa84e3d948a9fc373",),
    "risk_insight_consumption_restrictions": ("669e3087d6e30dd7e6d03e55",),
    "risk_insight_court_announcements": ("669f997d0839b73a327efb4f",),
    "risk_insight_court_hearings": ("66a0e123bc2d198e864482c4",),
    "risk_insight_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "risk_insight_intellectual_property_pledge": ("66a0e1ca10026dc291e21049",),
    "risk_insight_litigation_risk_profile": ("66bb1aa834d3cd3e43928163",),
    "risk_insight_penalties": ("66a24a59515324c521d6610d",),
    "risk_insight_serious_violations": ("669fb97b76742e172f2a5193",),
    "risk_insight_tax_arrears": ("66a2480300a6ab89702c993a",),
    "store_bigdata_catering_suppliers": ("66f3d8bf64bd2be52d68a11a",),
    "store_bigdata_company_restaurant_branches": ("66f3d8bf64bd2be52d68a0e9",),
    "store_bigdata_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "store_bigdata_offline_store_search": ("66ed53be15858a879f40242f",),
    "store_bigdata_restaurant_branch_stats": ("66f3d8c064bd2be52d68a159",),
    "supply_get_down_stream_enterprises": ("68c02fb58cc760ff46ee948e",),
    "supply_get_down_stream_products": ("68c02b268cc760ff46ee93c3",),
    "trademark_bigdata_detail": ("66ed53be15858a879f40232a",),
    "trademark_bigdata_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
    "trademark_bigdata_register_search": ("66c702b725f04ab44cd24cad",),
    "trademark_bigdata_trademark_profile": ("671357d127ab3417e1f3f21b",),
    "trademark_bigdata_trademark_search": ("66b485eadaf8c77fb249a3cc",),
    "trademark_bigdata_trademark_stats": ("66d5b7df537c3f61d646c2dc",),
}

DEFAULT_PRODUCT_QPS = 5.0


def _resolve_product_qps(default: float = DEFAULT_PRODUCT_QPS) -> float:
    raw = os.environ.get("HANDAAS_PRODUCT_QPS")
    if raw is None or not str(raw).strip():
        return default
    try:
        val = float(str(raw).strip())
    except ValueError:
        return default
    if val != val or val == float("inf") or val == float("-inf"):
        return default
    return val


class _AsyncProductRateLimiter:
    """相同 product_id 的异步频率限制器（默认 5 QPS，不同商品互不阻塞）。"""

    def __init__(self, qps: Optional[float] = None) -> None:
        self._fixed_qps = qps
        self._lock = threading.Lock()
        self._next_allowed: Dict[str, float] = {}

    def _qps(self) -> float:
        return _resolve_product_qps() if self._fixed_qps is None else self._fixed_qps

    def _reserve_wait(self, product_ids: Sequence[str]) -> float:
        qps = self._qps()
        keys = tuple(dict.fromkeys(pid for pid in product_ids if pid))
        if qps <= 0 or not keys:
            return 0.0
        interval = 1.0 / qps
        with self._lock:
            now = time.monotonic()
            if len(self._next_allowed) > 1024:
                self._next_allowed = {k: v for k, v in self._next_allowed.items() if v > now}
            scheduled = max([now, *(self._next_allowed.get(k, now) for k in keys)])
            next_slot = scheduled + interval
            for k in keys:
                self._next_allowed[k] = next_slot
            return max(0.0, scheduled - now)

    async def acquire(self, *product_ids: str) -> float:
        wait = self._reserve_wait(product_ids)
        if wait > 0:
            await asyncio.sleep(wait)
        return wait

    def reset(self, product_id: Optional[str] = None) -> None:
        with self._lock:
            if product_id is None:
                self._next_allowed.clear()
            else:
                self._next_allowed.pop(product_id, None)


_PRODUCT_RATE_LIMITER = _AsyncProductRateLimiter()


def _product_keys_for_tool(domain: str, tool: str) -> tuple[str, ...]:
    pids = TOOL_PRODUCT_IDS.get(tool)
    if pids:
        return pids
    return (f"{domain}:{tool}",)


class MultiMcpClient:
    """Manages one persistent MCP session per domain, reused across tool calls.

    Use as an async context manager so all sessions are closed cleanly::

        async with MultiMcpClient() as client:
            data = await client.call("risk", tool, args)
    """

    def __init__(self, domains: Optional[list[str]] = None) -> None:
        self._domains = domains or list(SERVER_REGISTRY)
        self._sessions: Dict[str, Any] = {}
        self._domain_locks: Dict[str, asyncio.Lock] = {}
        self._stack: contextlib.AsyncExitStack = contextlib.AsyncExitStack()

    async def __aenter__(self) -> "MultiMcpClient":
        await self._stack.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        # Close all sessions/streams; tolerate per-server shutdown errors so a
        # flaky stdio exit never masks real results.
        try:
            await self._stack.__aexit__(*exc)
        except BaseException as close_exc:  # noqa: BLE001 — best-effort cleanup
            print(f"⚠️  MCP 连接关闭异常（已忽略）: {close_exc}", file=__import__("sys").stderr)
        self._sessions.clear()

    async def ensure_session(self, domain: str) -> Any:
        """Open (or reuse) a persistent session for *domain*."""
        if domain in self._sessions:
            return self._sessions[domain]
        lock = self._domain_locks.setdefault(domain, asyncio.Lock())
        async with lock:
            return await self._ensure_session_locked(domain)

    async def _ensure_session_locked(self, domain: str) -> Any:
        if domain in self._sessions:
            return self._sessions[domain]
        conn = get_connection(domain)
        if not conn:
            raise MultiMcpError(
                f"未配置 MCP 连接 [{domain}]。请设置 SUPPLIER_EVALUATION_MCP_TOKEN 或 {REMOTE_URL_ENV.get(domain, 'HANDAAS_MCP_URL')}（Remote），"
                f"或设置 HANDAAS_MCP_SERVER_ROOT 指向 handaas-mcp-server 根目录（本地 stdio）。"
            )
        if conn["mode"] == "remote":
            session = await self._open_remote(conn["url"], conn.get("token", ""))
        else:
            session = await self._open_local(conn["server_path"])
        self._sessions[domain] = session
        return session

    async def _open_remote(self, url: str, token: str) -> Any:
        try:
            import httpx
            from mcp import ClientSession
            from mcp.client.streamable_http import streamable_http_client
        except Exception as exc:  # pragma: no cover
            raise MultiMcpError("需要 pip install 'mcp>=1.6.0' httpx") from exc
        headers: Dict[str, str] = {}
        if token and "token=" not in url:
            headers["Authorization"] = f"Bearer {token}"
        http_client = await self._stack.enter_async_context(
            _make_sse_safe_http_client(httpx, headers=headers, timeout=httpx.Timeout(120, read=300), follow_redirects=True)
        )
        streams = await self._stack.enter_async_context(streamable_http_client(url=url, http_client=http_client))
        read_stream, write_stream, *_ = streams
        session = await self._stack.enter_async_context(ClientSession(read_stream, write_stream))
        await session.initialize()
        return session

    async def _open_local(self, server_path: str) -> Any:
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except Exception as exc:  # pragma: no cover
            raise MultiMcpError("需要 pip install 'mcp>=1.6.0'") from exc
        server_cwd = str(pathlib.Path(server_path).resolve().parents[1])
        wrapper = str(pathlib.Path(__file__).resolve().parent / "mcp_server_wrapper.py")
        params = StdioServerParameters(command=_sys_exec(), args=[wrapper, server_path], env=local_stdio_env(), cwd=server_cwd)
        streams = await self._stack.enter_async_context(stdio_client(params))
        read_stream, write_stream, *_ = streams
        session = await self._stack.enter_async_context(ClientSession(read_stream, write_stream))
        await session.initialize()
        return session

    async def call(self, domain: str, tool: str, arguments: Dict[str, Any], *, timeout: int = 90) -> Any:
        """Call *tool* on *domain*'s MCP and return the extracted result.

        All errors (connection, timeout, protocol) are caught and returned as
        ``{"_error": ...}`` — never raised — so batch callers stay robust.
        """
        try:
            session = await self.ensure_session(domain)
            await _PRODUCT_RATE_LIMITER.acquire(*_product_keys_for_tool(domain, tool))
            result = await asyncio.wait_for(session.call_tool(tool, arguments), timeout=timeout)
            return _extract_tool_result(result)
        except Exception as exc:
            return {"_error": f"[{domain}:{tool}] {exc}"}

    async def list_tools(self, domain: str) -> Any:
        session = await self.ensure_session(domain)
        return _plain(await session.list_tools())

    async def warmup(self, domains: list[str]) -> None:
        """Open sessions sequentially BEFORE concurrent calls.

        Spawning 5 stdio MCP servers at once can exhaust resources or trip the
        MCP SDK's internal TaskGroup; establishing them one-by-one is far more
        reliable, and the sessions are then reused by concurrent tool calls.
        """
        for d in domains:
            try:
                await self.ensure_session(d)
            except Exception as exc:
                print(f"⚠️  连接 [{d}] 失败: {exc}", file=__import__("sys").stderr)

    async def call_many(self, calls: list[tuple[str, str, str, Dict[str, Any]]]) -> Dict[str, Any]:
        """Concurrently call multiple tools. ``calls`` = [(key, domain, tool, args), ...].

        Sessions are warmed up sequentially first; tool calls then run
        concurrently with full per-call error isolation.
        """
        # 1. Establish all sessions sequentially (robust against stdio churn)
        needed = []
        for _k, domain, _t, _a in calls:
            if domain not in needed:
                needed.append(domain)
        await self.warmup(needed)
        # 2. Fan out tool calls concurrently (each call() catches its own errors)
        async def _one(key: str, domain: str, tool: str, args: Dict[str, Any]) -> tuple[str, Any]:
            return key, await self.call(domain, tool, args)
        results: Dict[str, Any] = {}
        tasks = [asyncio.ensure_future(_one(k, d, t, a)) for k, d, t, a in calls]
        for coro in asyncio.as_completed(tasks):
            try:
                key, value = await coro
                results[key] = value
            except Exception as exc:
                # last-resort isolation: should not reach here because call() swallows errors
                results[f"_task_error_{len(results)}"] = {"_error": str(exc)}
        return results
