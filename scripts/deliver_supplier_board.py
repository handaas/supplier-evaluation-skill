#!/usr/bin/env python3
"""Offline interactive Supplier Admission Weighting & Veto Board HTML generator."""
from __future__ import annotations

import html
import json
import pathlib
from typing import Any, Dict, List, Mapping

from static_charts import embed_static_charts
from supplier_eval_model import build_supplier_scorecard_model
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
    m = __import__("re").search(r"-?\d+(?:\.\d+)?", s)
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
    """Render interactive offline Supplier Evaluation Weighting & Redline Board HTML."""
    core = payload.get("core_analysis") or {}
    model = core.get("supplier_scorecard") or build_supplier_scorecard_model(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    forensics = core.get("supplier_forensics") or build_supplier_forensics(
        model, report=payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    fkpis = forensics.get("summary_kpis") or {}
    ds_enabled = (payload.get("data_source") or {}).get("enabled_modules") or {}
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", True)
    )
    qual_s = forensics.get("qual_summary") or {}
    bid_s = forensics.get("bidding_summary") or {}
    stress_rows_html = "".join(
        f'<tr><td><strong>{_esc(s.get("dimension"))}</strong></td><td><span class="badge">{_esc(s.get("severity"))}</span></td>'
        f'<td>{_esc(s.get("signal_a"))} vs {_esc(s.get("signal_b"))}</td><td>{_esc(s.get("audit_action"))}</td></tr>'
        for s in (forensics.get("stress_checks") or [])
    ) or '<tr><td colspan="4" style="color:#64748b;">当前样本未触发履约承压冲突预警。</td></tr>'
    if deep_on:
        conf_rows_html = "".join(
            f'<tr><td><strong>{_esc(c.get("target_entity"))}</strong></td><td>{_esc(c.get("relation_role"))}</td>'
            f'<td><span class="badge">{_esc(c.get("conflict_type"))} · {_esc(c.get("severity"))}</span></td>'
            f'<td>{_esc(c.get("evidence_chain"))}</td></tr>'
            for c in (forensics.get("conflict_and_collusion") or [])
        ) or '<tr><td colspan="4" style="color:#64748b;">在已对比的采购方/同行范围内暂未检出股权、高管或同址同电冲突线索。</td></tr>'
        l4_strip_html = (
            f'<div>利益冲突/陪标线索：<strong>{fkpis.get("conflict_links", 0)} 项</strong>（已探 {fkpis.get("probed_entities", 0)} 家关联实体）</div>'
            f'<div>中标记录 / 高新证书：<strong>{bid_s.get("bid_count", 0)} 条 / {qual_s.get("hitech_count", 0)} 项</strong></div>'
            f'<div>关联客户参考：<strong>{_esc(qual_s.get("top_customers", "-"))}</strong></div>'
        )
        l4_conf_table = f'<div style="overflow-x:auto;"><table><thead><tr><th>关联排查主体</th><th>角色定位</th><th>冲突/合规类别</th><th>股权/实控人/高管/同址同电证据链</th></tr></thead><tbody>{conf_rows_html}</tbody></table></div>'
    else:
        l4_strip_html = ""
        l4_conf_table = ""
    f_title = (
        "深度尽调排查：履约压力测试 · 资质履历 · 采购方冲突与同行陪标穿透"
        if deep_on
        else "深度尽调排查：履约压力测试与资源核验"
    )
    forensic_panel_html = f"""
  <section class="card">
    <div class="panel-title">{f_title}</div>
    <div class="kpi-strip">
      <div>履约承压预警：<strong>{fkpis.get('stress_alerts', 0)} 项</strong></div>
      {l4_strip_html}
    </div>
    <div style="overflow-x:auto;margin-bottom:10px;"><table><thead><tr><th>履约承压维度</th><th>关注级</th><th>客观信号对照</th><th>驻厂核验动作</th></tr></thead><tbody>{stress_rows_html}</tbody></table></div>
    {l4_conf_table}
  </section>"""
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

    criteria = list(model.get("criteria") or [])
    risk_rows = list(model.get("risk_rows") or [])
    peer_comp = list(model.get("peer_comparison") or core.get("peer_comparison") or [])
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
            if not item_lbl or "主体身份" in item_lbl or item_lbl in seen_rdims:
                continue
            nv = _num_val(v.get("value"))
            if nv is not None:
                seen_rdims.add(item_lbl)
                risk_pairs.append((item_lbl, nv))

    chart_blocks: List[str] = []
    if weight_chart_data:
        chart_blocks.append(
            _chart_block(
                "采购准入评估参考权重结构（%，可于下方手动调优）",
                "pie",
                {"type": "pie", "donut": True, "data": weight_chart_data},
            )
        )
    if risk_pairs:
        chart_blocks.append(
            _chart_block(
                "红线合规与风险维度观察计数（公开检索）",
                "bar",
                {"type": "bar", "orient": "h", "names": [p[0] for p in risk_pairs][::-1], "values": [p[1] for p in risk_pairs][::-1]},
            )
        )
    if len(peer_comp) >= 2:
        p_rev = list(peer_comp)[::-1]
        chart_blocks.append(
            _chart_block(
                "多候选供应商综合评分横向对比（同口径基准参考）",
                "bar",
                {
                    "type": "bar",
                    "orient": "h",
                    "names": [str(p.get("name") or "-")[:16] for p in p_rev],
                    "values": [float(p.get("weighted_score") or 0) for p in p_rev],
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
            f'<td><strong>{_esc(p.get("rank"))}</strong></td>'
            f'<td><span class="badge">{_esc(p.get("role"))}</span></td>'
            f'<td><strong>{_esc(p.get("name"))}</strong></td>'
            f'<td><strong>{_esc(p.get("weighted_score_display"))}</strong></td>'
            f'<td><span class="badge {"veto-hit" if p.get("veto_triggered") else "veto-ok"}">{_esc(p.get("veto_status"))}</span></td>'
            f'<td>{_esc(p.get("registered_capital"))}</td>'
            f'<td>{_esc(p.get("hitech_cert_display"))}</td>'
            f'<td>{_esc(p.get("litigation_display"))}</td>'
            f'<td>{_esc(p.get("factory_channel_display"))}</td>'
            f'<td><strong>{_esc(p.get("recommendation"))}</strong></td></tr>'
            for p in peer_comp
        )
        peer_panel_html = f"""
  <section class="card" id="peer-comparison">
    <div class="panel-title"><span>多候选供应商横向比选总表（共 {len(peer_comp)} 家 · 同口径 6 维加权基准 + 红线一票否决）</span></div>
    <div class="kpi-strip">
      <div>参与横向比选主体：<strong>{len(peer_comp)} 家</strong></div>
      <div>红线门禁通过：<strong>{sum(1 for p in peer_comp if not p.get('veto_triggered'))} 家</strong></div>
      <div>触发一票否决：<strong>{sum(1 for p in peer_comp if p.get('veto_triggered'))} 家</strong></div>
      <div>当前综合排序第一：<strong>{_esc(peer_comp[0].get('name'))}（{_esc(peer_comp[0].get('weighted_score'))} 分）</strong></div>
    </div>
    <div style="overflow-x:auto;">
      <table>
        <thead><tr><th>排名</th><th>角色</th><th>供应商名称</th><th>加权基准总分</th><th>红线一票否决结果</th><th>注册资本</th><th>高新 / 资质证书</th><th>司法涉诉计数</th><th>工厂产线 / 渠道信号</th><th>比选建议</th></tr></thead>
        <tbody>{peer_trs}</tbody>
      </table>
    </div>
  </section>"""

    veto_html = "".join(
        f'<div class="veto-card {"veto-hit" if v.get("triggered") else ("veto-warn" if "核验" in str(v.get("status")) else "veto-ok")}">'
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
    )

    fa_html = "".join(
        f'<tr><td><strong>{_esc(a.get("id"))}</strong></td><td>{_esc(a.get("area"))}</td><td>{_esc(a.get("check"))}</td><td>{_esc(a.get("evidence"))}</td></tr>'
        for a in (model.get("audit_checklist") or [])
    )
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
.panel-title{{font-weight:700;color:var(--navy);font-size:14px;margin-bottom:10px;border-bottom:2px solid var(--border);padding-bottom:6px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px;}}
.chart-card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.chart-canvas{{width:100%;height:300px;}}
.veto-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px;}}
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
  <div class="notice"><strong>防幻觉与审厂边界：</strong>{_esc(model.get('banner_note'))} {_esc(model.get('methodology_note'))}</div>
  {charts_html}
  {peer_panel_html}
  <section class="card"><div class="panel-title">红线一票否决门禁卡</div><div class="veto-grid">{veto_html}</div></section>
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
      const w = parseFloat(tr.querySelector('.w-inp').value)||0;
      const sv = tr.querySelector('.s-sel').value;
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
      return [tds[0].innerText,tds[1].innerText,tds[2].innerText,tds[3].innerText,tr.querySelector('.w-inp').value,tr.querySelector('.s-sel').value||'待核验',tds[6].innerText].map(v=>'"'+String(v??'').replace(/"/g,'""')+'"').join(',');
    }}));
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
