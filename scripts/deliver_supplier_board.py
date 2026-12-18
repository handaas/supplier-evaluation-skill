#!/usr/bin/env python3
"""Offline interactive Supplier Admission Weighting, Dual-Track Redline & Cert Expiry Board HTML generator."""
from __future__ import annotations

import html
import json
import pathlib
import re
from typing import Any, Dict, List, Mapping

from static_charts import embed_static_charts
from supplier_eval_model import build_supplier_scorecard_model
from supplier_report_language import present_supplier_certificates, present_supplier_forensics, present_supplier_model
from supplier_forensics import build_supplier_forensics
from v2_visual_kit import sanitize_scope_copy


def _esc(val: Any) -> str:
    return html.escape("" if val is None else sanitize_scope_copy(val), quote=True)


def _num_val(val: Any) -> float | None:
    if val in (None, "", "-", "—") or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").rstrip("%")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


def _chart_block(title: str, chart_type: str, spec: Dict[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    return (
        '<div class="chart-card">'
        f'<div class="panel-title">{_esc(title)}</div>'
        f'<div class="chart-canvas" data-chart="{_esc(chart_type)}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def render_supplier_board_html(payload: Mapping[str, Any]) -> str:
    """Render interactive offline Supplier Evaluation Weighting, Dual-Track Redline & Cert Expiry Board HTML."""
    core = payload.get("core_analysis") or {}
    model = core.get("supplier_scorecard") or build_supplier_scorecard_model(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    forensics = core.get("supplier_forensics") or build_supplier_forensics(
        model, report=payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    model = present_supplier_model(model)
    forensics = present_supplier_forensics(forensics)
    cert_exp = present_supplier_certificates(payload.get("cert_expiry") or model.get("cert_expiry") or core.get("cert_expiry") or {})
    fkpis = forensics.get("summary_kpis") or {}
    ds_enabled = (payload.get("data_source") or {}).get("enabled_modules") or {}
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", True)
    )
    qual_s = forensics.get("qual_summary") or {}
    bid_s = forensics.get("bidding_summary") or {}
    buyer_checked = str(forensics.get("buyer_checked") or (payload.get("subject") or {}).get("buyer_company") or "").strip()

    stress_rows_html = "".join(
        f'<tr><td><strong>{_esc(s.get("dimension"))}</strong></td><td><span class="badge">{_esc(s.get("severity"))}</span></td>'
        f'<td>{_esc(s.get("signal_a"))} vs {_esc(s.get("signal_b"))}</td><td>{_esc(s.get("audit_action"))}</td></tr>'
        for s in (forensics.get("stress_checks") or [])
    ) or '<tr><td colspan="4" style="color:#64748b;">已核查的资料中未发现影响履约的风险线索。</td></tr>'

    if deep_on:
        empty_conf_msg = (
            f"已完成采购方「{buyer_checked}」及关联目标 1–4 级股权、实控人、董监高与同址同电核查（已剔除港股通/公募基金托管账户），暂未检出利益冲突线索。"
            if buyer_checked
            else "在已对比的采购方/同行范围内暂未检出股权、高管或同址同电冲突线索。"
        )
        conf_rows_html = "".join(
            f'<tr><td><strong>{_esc(c.get("target_entity"))}</strong></td><td>{_esc(c.get("relation_role"))}</td>'
            f'<td><span class="badge">{_esc(c.get("conflict_type"))} · {_esc(c.get("severity"))}</span></td>'
            f'<td>{_esc(c.get("evidence_chain"))}</td></tr>'
            for c in (forensics.get("conflict_and_collusion") or [])
        ) or f'<tr><td colspan="4" style="color:#166534;background:var(--good-bg);">{_esc(empty_conf_msg)}</td></tr>'
        l4_strip_html = (
            f'<div>利益冲突/陪标线索：<strong>{fkpis.get("conflict_links", 0)} 项</strong>（已核查 {fkpis.get("probed_entities", 0)} 家关联实体{" · 含采购方 " + _esc(buyer_checked) if buyer_checked else ""}）</div>'
            f'<div>招投标 / 高新证书：<strong>{bid_s.get("bid_count", 0)} 条 / {qual_s.get("hitech_count", 0)} 项</strong></div>'
            f'<div>关联客户参考：<strong>{_esc(qual_s.get("top_customers", "-"))}</strong></div>'
        )
        l4_conf_table = f'<div style="overflow-x:auto;margin-bottom:10px;"><table><thead><tr><th>关联排查主体</th><th>角色定位</th><th>冲突/合规类别</th><th>股权/实控人/高管/同址同电证据链</th></tr></thead><tbody>{conf_rows_html}</tbody></table></div>'
        subs = list(forensics.get("subsidiary_contagion") or [])[:8]
        if subs:
            sub_trs = "".join(
                f'<tr><td><strong>{_esc(x.get("name"))}</strong></td><td>{_esc(x.get("ratio"))}</td>'
                f'<td>{_esc(x.get("status"))}</td><td><span class="badge">{_esc(x.get("severity"))}</span></td>'
                f'<td>{_esc(x.get("risk_flags"))}</td></tr>'
                for x in subs
            )
            l4_sub_table = f'<div style="overflow-x:auto;"><table><thead><tr><th>核心被投子公司（抽检 {len(subs)} 家）</th><th>持股比例</th><th>经营状态</th><th>关注级</th><th>司法与执行记录</th></tr></thead><tbody>{sub_trs}</tbody></table></div>'
        else:
            l4_sub_table = ""
    else:
        l4_strip_html = ""
        l4_conf_table = ""
        l4_sub_table = ""

    f_title = (
        "履约能力、资质、采购方利益冲突及子公司风险"
        if deep_on
        else "履约能力及供货资源核查"
    )
    forensic_panel_html = f"""
  <section class="card">
    <div class="panel-title">{f_title}</div>
    <div class="kpi-strip">
      <div>履约承压提示：<strong>{fkpis.get('stress_alerts', 0)} 项</strong></div>
      {l4_strip_html}
    </div>
    <div style="overflow-x:auto;margin-bottom:10px;"><table><thead><tr><th>履约承压维度</th><th>关注级</th><th>客观信号对照</th><th>驻厂核验动作</th></tr></thead><tbody>{stress_rows_html}</tbody></table></div>
    {l4_conf_table}
    {l4_sub_table}
  </section>"""

    # Certificate Expiry & Qualification Monitoring Panel
    cert_panel_html = ""
    if isinstance(cert_exp, Mapping) and (
        cert_exp.get("total_certificates") is not None
        or cert_exp.get("cert_records")
        or cert_exp.get("alerts")
        or cert_exp.get("enterprise_qual_total")
    ):
        cw_lvl = str(cert_exp.get("warning_level") or "证照在期有效")
        cw_cls = "veto-hit" if ("断证" in cw_lvl or "90日" in cw_lvl or "已过期" in cw_lvl) else ("veto-warn" if ("半年" in cw_lvl or "缺口" in cw_lvl) else "veto-ok")
        cert_recs = list(cert_exp.get("cert_records") or [])
        cert_tags = "".join(f'<span class="badge" style="margin:2px 4px 2px 0;">{_esc(t)}</span>' for t in (cert_exp.get("cert_types") or [])[:10])
        eq_tags = "".join(f'<span class="badge" style="margin:2px 4px 2px 0;background:#dcfce7;color:#166534;">{_esc(t)}</span>' for t in (cert_exp.get("enterprise_qual_highlights") or [])[:6])
        tags_block = ""
        if cert_tags or eq_tags:
            tags_block = (
                '<div style="margin:8px 0 10px;font-size:12px;">'
                + (f'<div style="margin-bottom:4px;"><strong>核心管理/产品体系认证：</strong>{cert_tags}</div>' if cert_tags else "")
                + (f'<div><strong>代表企业专业资质：</strong>{eq_tags}</div>' if eq_tags else "")
                + '</div>'
            )
        if cert_recs:
            cert_trs = "".join(
                f'<tr class="{"peer-veto" if any(mark in str(r.get("alert_level")) for mark in ("断证", "已过期", "90天")) else ""}">'
                f'<td><strong>{_esc(r.get("cert_type"))}</strong></td>'
                f'<td>{_esc(r.get("cert_id"))}</td>'
                f'<td>{_esc(r.get("authority"))}</td>'
                f'<td>{_esc(r.get("publish_date"))}</td>'
                f'<td><strong>{_esc(r.get("expire_date"))}</strong></td>'
                f'<td>{_esc(r.get("days_display"))}</td>'
                f'<td><span class="badge {"veto-hit" if any(mark in str(r.get("alert_level")) for mark in ("断证", "已过期", "90天")) else ("veto-ok" if "有效" in str(r.get("alert_level")) else "")}">{_esc(r.get("alert_level"))}</span></td></tr>'
                for r in cert_recs
            )
            cert_tbl_html = (
                '<div style="overflow-x:auto;"><table>'
                '<thead><tr><th>证照类型</th><th>证书编号</th><th>发证/认定机关</th><th>发证日期</th><th>到期日期</th><th>剩余/状态</th><th>有效期及续证情况</th></tr></thead>'
                f'<tbody>{cert_trs}</tbody></table></div>'
            )
        else:
            cert_tbl_html = f'<div style="font-size:12px;color:var(--muted);padding:6px 2px;">{_esc(cert_exp.get("warning_headline") or "公开库暂未检索到高企/排污许可明细，请驻厂查验资质原件。")}</div>'

        cert_panel_html = f"""
  <section class="card" id="cert-expiry-panel">
    <div class="panel-title">
      <span>重要证照有效期及续证情况（评估基准日：{_esc(cert_exp.get('ref_date', '-'))}）</span>
      <span class="badge {cw_cls}">{_esc(cw_lvl)}</span>
    </div>
    <div class="kpi-strip">
      <div>资质认证总览：<strong>{_esc(cert_exp.get('total_certificates') if cert_exp.get('total_certificates') is not None else '-')} 项</strong>（本年新增 {_esc(cert_exp.get('certs_this_year') if cert_exp.get('certs_this_year') is not None else '-')} 项）</div>
      <div>企业专业资质：<strong>{_esc(cert_exp.get('enterprise_qual_total', 0))} 项</strong></div>
      <div>90日内临期预警：<strong>{cert_exp.get('expiring_90d_count', 0)} 项</strong></div>
      <div>已过期未见续证：<strong>{cert_exp.get('expired_unrenewed_count', 0)} 项</strong></div>
    </div>
    <div style="font-size:12.5px;margin-bottom:8px;"><strong>预警摘要：</strong>{_esc(cert_exp.get('warning_headline', '-'))}</div>
    {tags_block}
    {cert_tbl_html}
  </section>"""

    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

    criteria = list(model.get("criteria") or [])
    risk_rows = list(model.get("risk_rows") or [])
    peer_comp = list(model.get("peer_comparison") or core.get("peer_comparison") or [])
    peer_scores_available = len(peer_comp) >= 2 and all(p.get("weighted_score") is not None for p in peer_comp)
    weight_chart_data = [{"name": str(c.get("dimension") or ""), "value": round(float(c.get("weight") or 0) * 100)} for c in criteria]
    risk_pairs: List[tuple[str, float]] = []
    seen_rdims: set[str] = set()
    for r in risk_rows:
        rdim = str(r.get("风险维度") or "").strip()
        nv = _num_val(r.get("记录数"))
        if rdim and nv is not None and rdim not in seen_rdims:
            seen_rdims.add(rdim)
            risk_pairs.append((rdim, nv))
    if len(risk_pairs) < 3:
        for v in (model.get("veto_checks") or []):
            item_lbl = str(v.get("item") or "").strip()
            if not item_lbl or "主体身份" in item_lbl or "断证" in item_lbl or "续证" in item_lbl or item_lbl in seen_rdims:
                continue
            nv = _num_val(v.get("value"))
            if nv is not None:
                seen_rdims.add(item_lbl)
                risk_pairs.append((item_lbl, nv))

    chart_blocks: List[str] = []
    if weight_chart_data:
        chart_blocks.append(
            _chart_block(
                "采购准入评估参考权重结构（%）",
                "pie",
                {"type": "pie", "donut": True, "data": weight_chart_data},
            )
        )
    if risk_pairs:
        chart_blocks.append(
            _chart_block(
                "司法及合规事项公开记录数",
                "bar",
                {"type": "bar", "orient": "h", "names": [p[0] for p in risk_pairs][::-1], "values": [p[1] for p in risk_pairs][::-1]},
            )
        )
    if peer_scores_available:
        p_rev = list(peer_comp)[::-1]
        chart_blocks.append(
            _chart_block(
                "候选供应商综合得分对比（六项加权）",
                "bar",
                {
                    "type": "bar",
                    "orient": "h",
                    "names": [str(p.get("name") or "-")[:16] for p in p_rev],
                    "values": [float(p["weighted_score"]) for p in p_rev],
                },
            )
        )
    qr = (payload.get("data_source") or {}).get("quality_report") or {}
    cov = int(qr.get("coverage_pct") or 0)
    pop, tot = qr.get("populated_sections", 0), qr.get("total_sections", 0)
    if len(chart_blocks) < 3 or tot > 0:
        chart_blocks.append(
            _chart_block(
                "供应商多维公开证据覆盖度（缺项须现场核验）",
                "gauge",
                {"type": "gauge", "value": cov, "max": 100, "level": f"覆盖 {cov}%（{pop}/{tot} 节）"},
            )
        )
    charts_html = f'<div class="chart-grid">{"".join(chart_blocks)}</div>'

    peer_panel_html = ""
    if len(peer_comp) >= 2:
        peer_trs = "".join(
            f'<tr class="{"peer-veto" if p.get("veto_triggered") else ("peer-primary" if p.get("is_primary") else "")}">'
            f'<td><strong>{_esc(p.get("rank"))}</strong><br><span class="badge">{_esc(p.get("role"))}</span></td>'
            f'<td><strong>{_esc(p.get("name"))}</strong></td>'
            f'<td><strong>{_esc(p.get("weighted_score_display"))}</strong></td>'
            f'<td><span class="badge {"veto-hit" if p.get("veto_triggered") else ("veto-warn" if p.get("yellow_triggered") else "veto-ok")}">{_esc(p.get("veto_status"))}</span>'
            f'<div style="font-size:11px;color:var(--muted);margin-top:4px;">当前：{_esc(p.get("current_risk_display", "-"))}<br>历史：{_esc(p.get("historical_risk_display", "-"))}</div></td>'
            f'<td><div>{_esc(p.get("hitech_cert_display"))}</div>'
            f'<div style="font-size:11px;margin-top:3px;"><span class="badge {"veto-hit" if (p.get("expiring_90d_count") or p.get("expired_unrenewed_count")) else "veto-ok"}">{_esc(p.get("cert_expiry_level", "-"))}</span> {_esc(p.get("cert_expiry_display", "-"))}</div></td>'
            f'<td><div>{_esc(p.get("registered_capital"))}</div><div style="font-size:11px;color:var(--muted);margin-top:2px;">{_esc(p.get("rankings_display", "-"))}</div></td>'
            f'<td>{_esc(p.get("factory_channel_display"))}</td>'
            f'<td><strong>{_esc(p.get("recommendation"))}</strong></td></tr>'
            for p in peer_comp
        )
        green_n = sum(1 for p in peer_comp if not p.get("veto_triggered") and not p.get("yellow_triggered"))
        veto_n = sum(1 for p in peer_comp if p.get("veto_triggered"))
        yellow_n = sum(1 for p in peer_comp if p.get("yellow_triggered"))
        cert_warn_n = sum(1 for p in peer_comp if p.get("expiring_90d_count") or p.get("expired_unrenewed_count"))
        peer_panel_html = f"""
  <section class="card" id="peer-comparison">
    <div class="panel-title"><span>候选供应商比较（共 {len(peer_comp)} 家）</span></div>
    <div class="kpi-strip">
      <div>比选主体：<strong>{len(peer_comp)} 家</strong></div>
      <div>建议进入现场审核 <strong>{green_n} 家</strong>，须暂停准入 {veto_n} 家，附条件考察 {yellow_n} 家</div>
      <div>证照即将到期或未见续证：<strong>{cert_warn_n} 家</strong></div>
      <div>综合评分：<strong>{"已列示" if peer_scores_available else "产能资料待补"}</strong></div>
    </div>
    <div style="overflow-x:auto;">
      <table>
        <thead><tr><th>排名/角色</th><th>供应商名称</th><th>加权基准总分</th><th>准入风险（当前及近期／历史已结）</th><th>资质数量及证照有效期</th><th>注册资本与权威榜单</th><th>工厂产线与渠道履历</th><th>选用建议</th></tr></thead>
        <tbody>{peer_trs}</tbody>
      </table>
    </div>
  </section>"""

    def _veto_cls(v: Mapping[str, Any]) -> str:
        if v.get("triggered"):
            return "veto-hit"
        st = str(v.get("status") or "")
        if v.get("yellow_triggered") or any(w in st for w in ("黄灯", "附条件", "临期", "断证", "到期", "核验")):
            return "veto-warn"
        return "veto-ok"

    veto_html = "".join(
        f'<div class="veto-card {_veto_cls(v)}">'
        f'<div class="veto-top"><strong>{_esc(v.get("item"))}</strong><span class="badge">{_esc(v.get("status"))}</span></div>'
        f'<div class="veto-val">{_esc(v.get("value"))}</div></div>'
        for v in (model.get("veto_checks") or [])
    )

    crit_rows_html = "".join(
        f'<tr data-id="{_esc(c.get("id"))}">'
        f'<td><strong>{_esc(c.get("id"))}</strong></td>'
        f'<td><span class="badge">{_esc(c.get("dimension"))}</span></td>'
        f'<td>{_esc(c.get("criterion"))}</td>'
        f'<td>{_esc(c.get("fact"))}</td>'
        f'<td><input type="number" class="w-inp" min="0" max="100" step="5" value="{round(float(c.get("weight") or 0) * 100)}" style="width:68px;">%</td>'
        '<td><select class="s-sel"><option value="">待人工打分</option><option value="5">5 (优)</option><option value="4">4 (良)</option><option value="3">3 (中)</option><option value="2">2 (弱)</option><option value="1">1 (差)</option></select></td>'
        '<td class="c-out">待核验</td></tr>'
        for c in criteria
    ) or '<tr><td colspan="7" style="color:#64748b;">暂无评分维度记录。</td></tr>'

    fa_html = "".join(
        f'<tr><td><strong>{_esc(a.get("id"))}</strong></td><td>{_esc(a.get("area"))}</td><td>{_esc(a.get("check"))}</td><td>{_esc(a.get("evidence"))}</td></tr>'
        for a in (model.get("audit_checklist") or [])
    ) or '<tr><td colspan="4" style="color:#64748b;">暂无审厂清单项。</td></tr>'

    model_json = json.dumps({"subject": model.get("subject_name"), "criteria": criteria}, ensure_ascii=False).replace("</", "<\\/")

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(model.get('subject_name'))} · 供应商准入加权评估看板</title>
<style>
:root{{--bg:#f4f7fb;--card:#fff;--ink:#0f172a;--muted:#475569;--navy:#0b3768;--accent:#0284c7;--border:#dbe3ef;--red-bg:#fee2e2;--red-fg:#991b1b;--amber-bg:#fef3c7;--amber-fg:#92400e;--good-bg:#dcfce7;--good-fg:#166534;--badge:#e8f1fa;--badge-fg:#0b3768;}}
body.theme-dark{{--bg:#0b1220;--card:#111a2e;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1e3a5f;--accent:#38bdf8;--border:#24324d;--red-bg:#3b1820;--red-fg:#fca5a5;--amber-bg:#3b2d12;--amber-fg:#fcd34d;--good-bg:#143326;--good-fg:#86efac;--badge:#1b2c48;--badge-fg:#93c5fd;}}
*{{box-sizing:border-box;}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.55;}}
.topbar{{background:var(--navy);color:#fff;padding:18px 28px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;}}
.topbar h1{{margin:0;font-size:20px;}} .topbar .sub{{font-size:12px;opacity:.85;margin-top:4px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.3);background:rgba(255,255,255,.12);color:#fff;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:12px;}}
.wrap{{max-width:1280px;margin:0 auto;padding:20px;display:flex;flex-direction:column;gap:16px;}}
.notice{{background:var(--amber-bg);color:var(--amber-fg);border-left:4px solid #d97706;padding:10px 14px;border-radius:8px;font-size:12.5px;}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:16px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14px;margin-bottom:10px;border-bottom:2px solid var(--border);padding-bottom:6px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px;}}
.chart-card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.chart-canvas{{width:100%;height:300px;}}
.veto-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px;}}
.veto-card{{border:1px solid var(--border);border-radius:8px;padding:10px 12px;}}
.veto-hit{{background:var(--red-bg);color:var(--red-fg);border-left:4px solid #dc2626;}}
.veto-warn{{background:var(--amber-bg);color:var(--amber-fg);border-left:4px solid #d97706;}}
.veto-ok{{background:var(--good-bg);color:var(--good-fg);border-left:4px solid #16a34a;}}
.veto-top{{display:flex;justify-content:space-between;gap:6px;align-items:center;}} .veto-val{{font-size:12px;margin-top:4px;}}
.kpi-strip{{display:flex;gap:16px;flex-wrap:wrap;font-size:13px;background:var(--badge);color:var(--badge-fg);padding:10px 14px;border-radius:8px;margin-bottom:10px;}}
table{{width:100%;border-collapse:collapse;font-size:12px;}} th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
input,select{{padding:4px 7px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12px;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;}}
.badge.veto-hit{{background:var(--red-bg);color:var(--red-fg);border-left:none;}}
.badge.veto-warn{{background:var(--amber-bg);color:var(--amber-fg);border-left:none;}}
.badge.veto-ok{{background:var(--good-bg);color:var(--good-fg);border-left:none;}}
tr.peer-primary{{background:rgba(2,132,199,.07);}}
tr.peer-veto{{background:var(--red-bg);}}
@media print{{.actions{{display:none !important;}}}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <h1>{_esc(model.get('subject_name'))} · 供应商准入加权评估看板</h1>
    <div class="sub">定性：{_esc(model.get('verdict_level'))} ｜ 确认：{_esc(model.get('confirm_reason'))}</div>
  </div>
  <div class="actions">
    <button class="btn" id="btnTheme" type="button">切换暗夜/晴空</button>
    <button class="btn" id="btnCsv" type="button">导出评审打分卡 CSV</button>
    <button class="btn" onclick="window.print()" type="button">打印 / 存PDF</button>
  </div>
</header>
<main class="wrap">
  <div class="notice"><strong>准入条件与现场审核：</strong>{_esc(model.get('banner_note'))} {_esc(model.get('methodology_note'))}</div>
  {charts_html}
  {peer_panel_html}
  <section class="card">
    <div class="panel-title"><span>准入条件逐项核查</span></div>
    <div class="veto-grid">{veto_html}</div>
  </section>
  {cert_panel_html}
  {forensic_panel_html}
  <section class="card">
    <div class="panel-title"><span>采购委员会透明加权打分器（未填人工打分前不自动输出结论）</span></div>
    <div class="kpi-strip">
      <div>权重合计：<strong id="wTotal">100%</strong></div>
      <div>已录入人工评分数：<strong id="sCount">0/{len(criteria)}</strong></div>
      <div>当前加权总分（需全项填完）：<strong id="cScore">待完成人工核验</strong></div>
    </div>
    <div style="overflow-x:auto;">
      <table>
        <thead><tr><th>编号</th><th>评估维度</th><th>考核要点</th><th>公开线索与事实</th><th>权重(%)</th><th>人工审厂分(1-5)</th><th>折算分</th></tr></thead>
        <tbody id="scoreBody">{crit_rows_html}</tbody>
      </table>
    </div>
  </section>
  <section class="card">
    <div class="panel-title">驻厂审核必查清单</div>
    <div style="overflow-x:auto;">
      <table><thead><tr><th>编号</th><th>审核领域</th><th>现场核查动作</th><th>关联公开线索</th></tr></thead><tbody>{fa_html}</tbody></table>
    </div>
  </section>
</main>
<script>
const SUP_DATA = {model_json};
(function(){{
  function recalc(){{
    const rows = Array.from(document.querySelectorAll('#scoreBody tr'));
    let wSum = 0, filled = 0, scoreSum = 0;
    rows.forEach(tr=>{{
      const wEl = tr.querySelector('.w-inp');
      const sEl = tr.querySelector('.s-sel');
      if(!wEl || !sEl) return;
      const w = parseFloat(wEl.value)||0;
      const sv = sEl.value;
      const out = tr.querySelector('.c-out');
      wSum += w;
      if(sv!==''){{
        filled += 1;
        const pts = (w/100)*parseFloat(sv)*20;
        scoreSum += pts;
        out.textContent = pts.toFixed(1);
      }}else{{
        out.textContent = '待核验';
      }}
    }});
    document.getElementById('wTotal').textContent = wSum.toFixed(0)+'%';
    document.getElementById('sCount').textContent = filled+'/'+rows.length;
    document.getElementById('cScore').textContent = (filled===rows.length && Math.abs(wSum-100)<0.1) ? scoreSum.toFixed(1)+' 分' : '待人工打分/校验权重100%';
  }}
  document.querySelectorAll('.w-inp,.s-sel').forEach(el=>el.addEventListener('input',recalc));
  recalc();
  document.getElementById('btnTheme').onclick=()=>document.body.classList.toggle('theme-dark');
  document.getElementById('btnCsv').onclick=()=>{{
    const rows = Array.from(document.querySelectorAll('#scoreBody tr'));
    const head = ['编号','评估维度','考核要点','公开线索','权重(%)','人工审厂分','折算分'];
    const lines = [head.join(',')].concat(rows.map(tr=>{{
      const tds = tr.querySelectorAll('td');
      if(tds.length < 7) return '';
      return [tds[0].innerText,tds[1].innerText,tds[2].innerText,tds[3].innerText,tr.querySelector('.w-inp').value,tr.querySelector('.s-sel').value||'待核验',tds[6].innerText].map(v=>'"'+String(v??'').replace(/"/g,'""')+'"').join(',');
    }}).filter(Boolean));
    const blob=new Blob(['\\uFEFF'+lines.join('\\n')],{{type:'text/csv;charset=utf-8;'}});
    const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download=(SUP_DATA.subject||'供应商')+'_准入打分卡.csv'; a.click();
  }};
}})();
</script>
<script>{vendor_js}</script>
<script>
(function(){{
  if(typeof echarts==='undefined'||typeof handaasChartOption!=='function') return;
  document.querySelectorAll('.chart-frame').forEach(function(frame){{
    var el=frame.querySelector('.chart-canvas'); if(!el) return;
    try{{var spec=JSON.parse(el.getAttribute('data-spec')||'{{}}');var opt=handaasChartOption(spec);if(!opt)return;var ch=echarts.init(el,null,{{renderer:'svg'}});ch.setOption(opt);frame.setAttribute('data-chart-state','interactive');var st=frame.querySelector('.chart-status');if(st)st.textContent='交互视图已就绪';}}catch(e){{}}
  }});
}})();
</script>
</body>
</html>"""
    return embed_static_charts(html_doc, vendor_path)
