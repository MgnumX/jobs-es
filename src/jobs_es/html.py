"""Genera jobs_es.html: un único archivo autónomo, filtrable offline."""
import datetime as dt
from html import escape
import json
from pathlib import Path
from urllib.parse import urlsplit

from .normalize import (
    MIN_HOURLY,
    classify_hiring_channel,
    detect_gross_status,
    extract_city_from_title,
    quality,
    rent_info,
)

OUT = Path(__file__).resolve().parents[2] / "jobs_es.html"
REPORT_PATH = Path(__file__).resolve().parents[2] / "data" / "report.json"


def safe_http_url(url: str | None) -> str:
    """Allow only http/https URLs; return '#' for unsafe or malformed schemes."""
    raw = (url or "").strip()
    if not raw:
        return "#"
    try:
        parts = urlsplit(raw)
    except ValueError:
        return "#"
    if parts.scheme.lower() in {"http", "https"} and parts.netloc:
        return raw
    return "#"

_CSS = """
/* =========================================================
   IBERIAN EDITORIAL LEDGER · SLATE & BRASS
   ========================================================= */
:root {
  --canvas: #0E1318;
  --surface: #141B22;
  --surface-raised: #1B242D;
  --ink: #F2EFE9;
  --muted: #93A0AE;
  --faint: #677483;
  --brass: #D4AF6A;
  --brass-soft: rgba(212, 175, 106, 0.14);
  --jade: #47B881;
  --jade-soft: rgba(71, 184, 129, 0.14);
  --crimson: #E06C75;
  --crimson-soft: rgba(224, 108, 117, 0.14);
  --sky: #7BAAD8;
  --sky-soft: rgba(123, 170, 216, 0.12);
  --line: rgba(242, 239, 233, 0.10);
  --line-strong: rgba(242, 239, 233, 0.18);
  --radius-md: 12px;
  --radius-sm: 8px;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{
  margin:0;color:var(--ink);
  font:15px/1.5 'Plus Jakarta Sans',ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  -webkit-font-smoothing:antialiased; text-rendering:optimizeLegibility;
  background:
    radial-gradient(960px 420px at 18% 0%, rgba(212, 175, 106, 0.08), transparent 65%),
    radial-gradient(760px 380px at 88% 4%, rgba(71, 184, 129, 0.06), transparent 65%),
    var(--canvas);
  min-height:100vh;
}
::selection{background:rgba(212,175,106,0.28);color:var(--ink)}
a{color:var(--ink);text-decoration:none;transition:color 0.15s ease}
a:hover{color:var(--brass)}
:focus-visible{outline:2px solid var(--brass);outline-offset:2px}
.shell{max-width:1160px;margin:0 auto;padding:0 24px}

/* Masthead */
.masthead{padding:34px 0 22px;border-bottom:1px solid var(--line)}
.masthead-grid{display:flex;justify-content:space-between;align-items:flex-end;gap:28px;flex-wrap:wrap}
.masthead-copy{flex:1 1 480px;min-width:0}
.masthead h1{
  margin:0;
  font-family:'Instrument Serif',Georgia,"Times New Roman",serif;
  font-size:clamp(2.35rem,4.5vw,3.5rem);
  font-weight:400;line-height:1.02;letter-spacing:-0.02em;color:var(--ink);
}
.masthead .sub{margin:8px 0 0;color:var(--muted);font-size:15px;max-width:64ch}
#status{
  margin-top:14px;display:inline-flex;align-items:center;gap:8px;
  padding:5px 12px;border-radius:999px;
  background:var(--surface);border:1px solid var(--line);
  font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums;
}
.kpis{display:flex;gap:24px;align-items:flex-end;flex-wrap:wrap;padding:12px 18px;border-radius:var(--radius-md);background:var(--surface);border:1px solid var(--line)}
.kpi{display:flex;flex-direction:column;gap:2px}
.kpi-val{font-size:22px;font-weight:700;color:var(--ink);font-variant-numeric:tabular-nums;line-height:1.1}
.kpi-val.accent{color:var(--brass)}
.kpi-lbl{font-size:12px;color:var(--muted)}

/* Sticky Control Dock */
#bar{
  position:sticky;top:12px;z-index:60;
  margin:20px auto 0;padding:14px 16px;
  background:rgba(20, 27, 34, 0.92);
  -webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);
  border:1px solid var(--line-strong);border-radius:var(--radius-md);
  box-shadow:0 16px 40px rgba(0,0,0,0.34);
  display:flex;flex-direction:column;gap:12px;
}
.bar-row{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.bar-row-secondary{padding-top:10px;border-top:1px solid var(--line);justify-content:space-between}
.field-pay{display:inline-flex;align-items:center;gap:8px;font-size:13px;color:var(--muted);white-space:nowrap}
input,select{
  background:var(--canvas);border:1px solid var(--line-strong);border-radius:var(--radius-sm);
  padding:8px 11px;font:inherit;font-size:13.5px;color:var(--ink);
  transition:border-color 0.15s ease;
}
#q{flex:1 1 220px;min-width:180px}
#minPay{width:76px;text-align:right;font-variant-numeric:tabular-nums}
select{color-scheme:dark;cursor:pointer}
select option,select optgroup{color:var(--ink);background:var(--surface)}
input:focus-visible,select:focus-visible{border-color:var(--brass);outline:none;box-shadow:0 0 0 3px var(--brass-soft)}

.chips{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.chip{
  cursor:pointer;appearance:none;-webkit-appearance:none;
  font:inherit;font-size:12.5px;font-weight:500;line-height:1.2;
  color:var(--muted);background:transparent;
  border:1px solid var(--line-strong);border-radius:999px;
  padding:6px 12px;transition:all 0.15s ease;
}
.chip:hover{color:var(--ink);border-color:var(--brass);background:var(--brass-soft)}
.chip.on{color:#11161C;background:var(--brass);border-color:var(--brass);font-weight:600}
.chip.preset{color:var(--ink);background:var(--surface-raised)}
.chip.preset:hover{border-color:var(--brass);color:var(--brass)}

.toggles{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.pill{
  display:inline-flex;align-items:center;gap:6px;cursor:pointer;
  padding:5px 10px;border-radius:999px;font-size:12.5px;color:var(--muted);
  border:1px solid var(--line);background:var(--canvas);
  transition:all 0.15s ease;user-select:none;
}
.pill input{margin:0;accent-color:var(--brass);cursor:pointer}
.pill:hover{color:var(--ink);border-color:var(--line-strong)}
.pill:has(input:checked){color:var(--ink);border-color:var(--brass);background:var(--brass-soft)}

/* Main Ledger */
main{padding:20px 0 64px}
.count{font-size:13px;color:var(--muted);margin:0 0 12px;font-variant-numeric:tabular-nums}
#list,#monthlyList{
  display:flex;flex-direction:column;
  background:var(--surface);border:1px solid var(--line);border-radius:var(--radius-md);
  overflow:hidden;
}
.row{
  display:flex;justify-content:space-between;align-items:flex-start;gap:24px;
  padding:18px 20px;border-bottom:1px solid var(--line);
  transition:background 0.14s ease;
}
.row:last-child{border-bottom:none}
.row:hover{background:var(--surface-raised)}
.row-main{flex:1 1 auto;min-width:0}
.row-title{font-size:16.5px;font-weight:600;line-height:1.35;color:var(--ink)}
.row-title a{color:var(--ink)}
.row-title a:hover{color:var(--brass)}
.meta{font-size:13px;color:var(--muted);margin-top:5px;display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.badges{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.badge{
  display:inline-flex;align-items:center;padding:2px 8px;border-radius:6px;
  font-size:11px;font-weight:600;letter-spacing:0.02em;white-space:nowrap;
  border:1px solid var(--line);background:rgba(242,239,233,0.04);color:var(--muted);
}
.badge.new{background:var(--brass);color:#11161C;border-color:var(--brass)}
.badge.salary{background:var(--brass-soft);color:var(--brass);border-color:rgba(212,175,106,0.30)}
.badge.direct{background:var(--jade-soft);color:var(--jade);border-color:rgba(71,184,129,0.28)}
.badge.urgent{background:var(--crimson-soft);color:var(--crimson);border-color:rgba(224,108,117,0.30)}
.badge.blue{background:var(--sky-soft);color:var(--sky);border-color:rgba(123,170,216,0.26)}
.badge.est{background:var(--sky-soft);color:var(--sky);border-color:rgba(123,170,216,0.26)}
.badge.housing,.badge.food{background:rgba(242,239,233,0.07);color:var(--ink)}

.row-pay{
  flex:0 0 auto;min-width:220px;text-align:right;
  font-variant-numeric:tabular-nums;
}
.row.is-est{border-left:2px solid var(--sky);background:rgba(123,170,216,0.035)}
.row.is-est:hover{background:rgba(123,170,216,0.07)}
.pay-est-tag{display:inline-flex;align-items:center;vertical-align:middle;margin-right:6px;padding:2px 6px;border-radius:5px;font-size:10px;font-weight:700;letter-spacing:0.04em;background:var(--sky-soft);color:var(--sky);border:1px solid rgba(123,170,216,0.34)}
.pay-fig{font-size:21px;font-weight:700;color:var(--brass);line-height:1.15;letter-spacing:-0.01em}
.pay-fig.est{color:var(--sky)}
.pay-fig.nd{color:var(--faint);font-size:15px;font-weight:600}
.pay-ratio{margin-top:4px;font-size:12.5px;font-weight:600;color:var(--muted)}
.pay-ratio.good{color:var(--jade)}
.pay-raw{margin-top:3px;font-size:12px;color:var(--muted);max-width:280px;margin-left:auto;overflow-wrap:anywhere}
.empty{padding:42px 24px;text-align:center;color:var(--muted);font-size:14.5px}

/* Monthly Section & History */
#monthlySection{margin-top:40px}
#monthlySection h2{
  font-family:'Instrument Serif',Georgia,serif;font-weight:400;font-size:28px;
  margin:0 0 6px;letter-spacing:-0.01em;color:var(--ink);
}
#monthlySection .note{color:var(--muted);font-size:13.5px;margin:0 0 14px;max-width:74ch}
#jobandtalentHistory,#methodology{
  margin-top:36px;padding:16px 20px;
  background:var(--surface);border:1px solid var(--line);border-radius:var(--radius-md);
}
#jobandtalentHistory summary,#methodology summary{cursor:pointer;font-size:15px;font-weight:600;color:var(--ink)}
#jobandtalentHistory .note,#methodology .note{color:var(--muted);font-size:13px;margin:8px 0 12px}
#methodology ul{margin:10px 0 0;padding-left:18px;color:var(--muted);font-size:13.5px;line-height:1.6}
#methodology li+li{margin-top:6px}
#methodology strong{color:var(--ink)}
#jobandtalentHistory ul{list-style:none;margin:0;padding:0}
#jobandtalentHistory li{border-top:1px solid var(--line);padding:10px 0;display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap}
#jobandtalentHistory li .score{font-size:13px;color:var(--brass);font-variant-numeric:tabular-nums}
.source-credit{margin-top:24px;font-size:12.5px;color:var(--faint)}
.source-credit a{color:var(--muted);text-decoration:underline;text-underline-offset:3px}
.masthead-links{display:inline-flex;gap:14px;align-items:center;margin-left:12px;flex-wrap:wrap}
.meta-link{font-size:12.5px;color:var(--muted);border-bottom:1px solid var(--line-strong);padding-bottom:1px}
.meta-link:hover{color:var(--brass);border-bottom-color:var(--brass)}

@media (max-width:720px){
  .shell{padding:0 14px}
  .masthead{padding:22px 0 16px}
  .kpis{width:100%;justify-content:space-between;gap:14px;padding:10px 14px}
  #bar{position:static;padding:12px}
  .row{flex-direction:column;gap:12px;padding:16px 14px}
  .row-pay{min-width:0;width:100%;text-align:left;padding-top:8px;border-top:1px dashed var(--line)}
  .pay-raw{margin-left:0;max-width:none}
}
@media (prefers-reduced-motion:reduce){*{transition:none!important}html{scroll-behavior:auto}}
"""


_BODY = """
<div class="shell">
<header class="masthead">
  <div class="masthead-grid">
    <div class="masthead-copy">
      <h1>Jobs España</h1>
      <p class="sub">Salario bruto por hora y ratio orientativo frente al alquiler de habitación en España.{snapshot_note}</p>
      <div id="status">{status_line}</div>
      <div id="freshBadge" class="note" hidden></div>
      <button id="refreshBtn" class="meta-link" type="button" hidden>↻ Actualizar ahora</button>
      <span class="masthead-links">
        <a class="meta-link" href="https://github.com/MgnumX/jobs-es" target="_blank" rel="noopener noreferrer">Código en GitHub</a>
        <a class="meta-link" href="https://mgnumx.github.io/work/jobs-es/" target="_blank" rel="noopener noreferrer">Caso de estudio</a>
        <a class="meta-link" href="https://mgnumx.github.io" target="_blank" rel="noopener noreferrer">Por MgnumX</a>
      </span>
    </div>
    <div class="kpis" aria-label="Resumen de ofertas visibles">
      <div class="kpi"><span class="kpi-val accent" id="kpiShown">0</span><span class="kpi-lbl">ofertas visibles</span></div>
      <div class="kpi"><span class="kpi-val" id="kpiMedian">—</span><span class="kpi-lbl" id="kpiMedianLbl">mediana €/h</span></div>
      <div class="kpi"><span class="kpi-val" id="kpiTop">—</span><span class="kpi-lbl">máximo €/h</span></div>
    </div>
  </div>
  <div id="bar">
    <div class="bar-row">
      <input id="q" placeholder="Buscar puesto, empresa o ciudad..." size="22">
      <label class="field-pay">Mín. €/h <input type="number" id="minPay" min="0" step="0.5" value="0"></label>
      <select id="sec"><option value="todos">Todos los sectores</option>{sec_opts}</select>
      <select id="prov"><option value="todas">Todas las provincias</option>{prov_opts}</select>
      <select id="sort"><option value="hourly" selected>€/h bruto ↓</option>
        <option value="score">Calidad-precio</option><option value="new">Más nuevas</option></select>
      <button type="button" id="presetStrict" class="chip preset">≥15 €/h estricto</button>
      <button type="button" id="presetAll" class="chip preset">Ver todas</button>
    </div>
    <div class="bar-row bar-row-secondary">
      <div class="chips">{chips}</div>
      <div class="toggles">
        <label class="pill"><input type="checkbox" id="unknownGross" checked> bruto no indicado</label>
        <label class="pill"><input type="checkbox" id="estimates"> incluir estimados</label>
        <label class="pill"><input type="checkbox" id="direct"> directa</label>
        <label class="pill"><input type="checkbox" id="hous"> alojamiento</label>
        <label class="pill"><input type="checkbox" id="food"> comida</label>
        <label class="pill"><input type="checkbox" id="urgent"> urgente</label>
        <label class="pill"><input type="checkbox" id="fresh"> ≤72h</label>
        <label class="pill"><input type="checkbox" id="fnew"> solo nuevas</label>
      </div>
    </div>
  </div>
</header>
<main>
  <div class="count" id="count"></div>
  <div id="list"></div>
  <section id="monthlySection" aria-labelledby="monthlyTitle" hidden>
    <h2 id="monthlyTitle">Salario bruto mensual confirmado · €/h no verificable</h2>
    <p class="note">Se muestran aparte: el salario mensual está publicado, pero no hay base suficiente para calcular una tarifa bruta por hora. No cumplen por sí solas el corte estricto; «incluir estimados» puede mostrar una estimación claramente marcada.</p>
    <div class="count" id="monthlyCount"></div>
    <div id="monthlyList"></div>
  </section>
  <details id="methodology">
    <summary>Metodología, fuentes de alquiler y limitaciones</summary>
    <ul>
      <li><strong>4 niveles salariales:</strong> <code>HORA PUBLICADA</code> (tarifa por hora literal), <code>CALCULADO VERIFICADO</code> (equivalencia exacta con horas semanales y pagas publicadas), <code>ESTIMADO</code> (rango mensual/anual sin horas o convenio orientativo, oculto por defecto) y <code>SIN SALARIO</code>.</li>
      <li><strong>Confirmación de bruto separada:</strong> <code>BRUTO CONFIRMADO</code> exige mención explícita de bruto; <code>BRUTO NO INDICADO</code> indica importe publicado sin aclarar bruto/neto; los importes netos se excluyen de estadísticas brutas.</li>
      <li><strong>Canales de contratación:</strong> <code>DIRECTA</code> (empleador directo), <code>ETT</code> (empresa de trabajo temporal), <code>INTERMEDIARIO</code> (agregador sin empleador final confirmado) y <code>CANAL N/D</code>.</li>
      <li><strong>Supuestos orientativos de alquiler (enero 2026):</strong> sin fuente externa observada; son supuestos internos de habitación compartida por municipio/área metropolitana o provincia (fallback genérico 350 €/mes excluido de rankings municipales). Ratio: <code>(€/h) ÷ (habitación / 175 h)</code>.</li>
      <li><strong>Vigencia y cobertura de fuentes:</strong> ventana activa de 14 días desde el último rastreo; en el último rastreo automático <code>randstad</code> devolvió 0 ofertas (causa no verificada).</li>
    </ul>
  </details>
  {jobandtalent_history}
  {source_credit}
</main>
</div>
<script>window.EMBEDDED_AT="{embedded_at}";const JOBS={jobs};const STATUS={status_json};{js}</script>
"""

_JS = r"""
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const safeUrl=u=>{const s=String(u??'').trim();return /^https?:\/\//i.test(s)?esc(s):'#';};
const SEC_ES={hosteleria:'hostelería',logistica:'logística',comercio:'comercio',temporada:'temporada',industria:'industria',artes_graficas:'artes gráficas',otros:'otros'};
try{ const s=document.getElementById('status'); if(s && typeof STATUS==='string') s.textContent=STATUS; }catch(e){}
const isGross=j=>/\bbrut(?:[oa]s?|s?)\b/i.test(j.salary_text||'');
let state={q:'',sec:'todos',prov:'todas',hous:false,food:false,direct:false,urgent:false,fresh:false,fnew:false,minPay:0,unknownGross:true,estimates:false,sort:'hourly'};
function render(){
  const cut=Date.now()-72*3600*1000;
  let rows=JOBS.filter(j=>{
    if(j.source==='mashumanos'){
      const checked=Date.parse(j.checked||'');
      if(!Number.isFinite(checked)||Date.now()-checked>24*3600*1000)return false;
    }
    const pay=j.explicit?(isGross(j)||state.unknownGross?j.hourly:null):(state.estimates?j.est:null);
    if(pay==null||pay<state.minPay)return false;
    if(state.hous&&!j.housing)return false;
    if(state.food&&!j.food)return false;
    if(state.direct&&!j.direct)return false;
    if(state.urgent&&!j.urgent)return false;
    if(state.fnew&&!j.new)return false;
    if(state.fresh){const t=Date.parse(j.posted||'')||Date.parse(j.seen||'')||0;
      if(t&&t<cut)return false;}
    if(state.sec!=='todos'&&j.sector!==state.sec)return false;
    if(state.prov!=='todas'&&j.province!==state.prov)return false;
    if(state.q){const s=(j.title+' '+j.company+' '+j.city).toLowerCase();
      if(!s.includes(state.q))return false;}
    return true;});
  const eff=j=>j.eff!=null?j.eff:-1;
  rows.sort({score:(a,b)=>((b.score??-1)-(a.score??-1))||((b.explicit?1:0)-(a.explicit?1:0)),
             hourly:(a,b)=>((b.explicit?1:0)-(a.explicit?1:0))||(eff(b)-eff(a))||((isGross(b)?1:0)-(isGross(a)?1:0)),
             new:(a,b)=>(b.posted||'').localeCompare(a.posted||'')}[state.sort]);
  $('count').textContent=rows.length+' de '+JOBS.length+' ofertas';
  const pays=rows.map(j=>j.hourly??(state.estimates?j.est:null)).filter(v=>v!=null).sort((a,b)=>a-b);
  $('kpiShown').textContent=String(rows.length);
  $('kpiMedian').textContent=pays.length?pays[Math.floor(pays.length/2)].toFixed(2)+' €':'—';
  $('kpiMedianLbl').textContent=state.estimates?'mediana €/h (inc. est.)':'mediana €/h';
  $('kpiTop').textContent=pays.length?pays[pays.length-1].toFixed(2)+' €':'—';
  $('list').innerHTML=rows.map(j=>{
    const hous=j.housing||j.hous; const food=j.food; const direct=j.direct; const urgent=j.urgent;
    const badges=[];
    if(j.new) badges.push('<span class="badge new">NUEVA</span>');
    const sk=j.salary_kind||(j.explicit?'published_hourly':(j.est?'estimated':'unknown'));
    const gs=j.gross_status||(isGross(j)?'confirmed_gross':(j.salary_text?'unspecified':'unknown'));
    if(j.explicit){
      const kindLbl=sk==='calculated_verified'?'EQ. BRUTA':'HORA PUBLICADA';
      const grossLbl=gs==='confirmed_gross'?(sk==='calculated_verified'?'BRUTO CONFIRMADO':'BRUTO PUBLICADO'):(gs==='net'?'NETO':'BRUTO NO INDICADO');
      badges.push(`<span class="badge salary">${kindLbl}</span>`);
      badges.push(`<span class="badge">${grossLbl}</span>`);
    } else if(j.est || sk==='estimated'){
      badges.push('<span class="badge est">ESTIMADO</span>');
      if(gs==='confirmed_gross') badges.push('<span class="badge">BRUTO CONFIRMADO</span>');
      else if(gs==='unspecified') badges.push('<span class="badge">BRUTO NO INDICADO</span>');
    }
    if(hous) badges.push('<span class="badge housing">ALOJAMIENTO</span>');
    if(food) badges.push('<span class="badge food">COMIDA</span>');
    const hc=j.hiring_channel||(direct?'direct':'ett');
    if(hc==='direct') badges.push('<span class="badge direct">DIRECTA</span>');
    else if(hc==='ett') badges.push('<span class="badge ett">ETT</span>');
    else if(hc==='intermediary') badges.push('<span class="badge blue">INTERMEDIARIO</span>');
    else badges.push('<span class="badge">CANAL N/D</span>');
    if(urgent) badges.push('<span class="badge urgent">URGENTE</span>');
    const isEst=!j.hourly&&j.est!=null;
    const payHtml=j.hourly
      ?`<div class="pay-fig">${j.hourly.toFixed(2)} €/h</div>`
      :j.est?`<div class="pay-fig est" title="Estimación orientativa (${esc(j.est_src||'convenio')}). No publicada como tarifa horaria."><span class="pay-est-tag">ESTIMADO</span>~${j.est.toFixed(2)} €/h</div>`
      :`<div class="pay-fig nd">n/d</div>`;
    return `<article class="row${isEst?' is-est':''}">
    <div class="row-main">
      <div class="row-title"><a href="${safeUrl(j.url)}" target="_blank" rel="noopener noreferrer">${esc(j.title)}</a></div>
      <div class="meta"><span>${esc(j.company||'-')}</span> · <span>${esc(j.city||j.province||'España')}</span>
        <span class="badge blue">${esc(j.source)}</span>
        <span class="badge">${SEC_ES[j.sector]||esc(j.sector)}</span>
        ${j.source==='mashumanos'&&j.checked?'<span>· comprobada '+esc(j.checked.slice(0,10))+'</span>':''}
        ${j.posted?'<span>· '+esc(j.posted)+'</span>':''}</div>
      <div class="badges">${badges.join('')}</div>
    </div>
    <div class="row-pay">${payHtml}
      ${j.score?`<div class="pay-ratio${j.score>=3?' good':''}">x${j.score} alquiler local</div>`:''}
      ${j.salary_text?`<div class="pay-raw">${esc(j.salary_text)}</div>`:''}
      ${isEst?`<div class="pay-raw">Estimación · ${esc(j.est_src||'orientativa')}</div>`:''}</div>
  </article>`}).join('')||'<div class="empty">Sin ofertas con estos filtros. Prueba a bajar el mínimo €/h o pulsar «Ver todas».</div>';
  const monthly=JOBS.filter(j=>{
    if(!j.monthly_gross_unverified)return false;
    if(state.hous&&!j.housing||state.food&&!j.food||state.direct&&!j.direct||state.urgent&&!j.urgent||state.fnew&&!j.new)return false;
    if(state.fresh){const t=Date.parse(j.posted||'')||Date.parse(j.seen||'')||0;if(t&&t<cut)return false;}
    if(state.sec!=='todos'&&j.sector!==state.sec)return false;
    if(state.prov!=='todas'&&j.province!==state.prov)return false;
    if(state.q&&!(`${j.title} ${j.company} ${j.city}`).toLowerCase().includes(state.q))return false;
    return true;
  });
  $('monthlySection').hidden=!monthly.length;
  $('monthlyCount').textContent=monthly.length+' ofertas; fuera del corte estricto por €/h no verificable';
  $('monthlyList').innerHTML=monthly.map(j=>`<article class="row">
    <div class="row-main">
      <div class="row-title"><a href="${safeUrl(j.url)}" target="_blank" rel="noopener noreferrer">${esc(j.title)}</a></div>
      <div class="meta"><span>${esc(j.company||'-')}</span> · <span>${esc(j.city||j.province||'España')}</span>
        <span class="badge blue">${esc(j.source)}</span>
        <span class="badge">${SEC_ES[j.sector]||esc(j.sector)}</span></div>
      <div class="badges"><span class="badge blue">SALARIO MENSUAL</span></div>
    </div>
    <div class="row-pay"><div class="pay-fig nd">€/h n/d</div>
      <div class="pay-raw">${esc(j.salary_text)}</div></div>
  </article>`).join('');
}
for(const[id,key,type]of[['q','q'],['sec','sec'],['prov','prov'],['sort','sort'],['estimates','estimates','c'],['unknownGross','unknownGross','c'],
    ['hous','hous','c'],['food','food','c'],['direct','direct','c'],
    ['urgent','urgent','c'],['fresh','fresh','c'],['fnew','fnew','c']])
  $(id).addEventListener('input',e=>{state[key]=type==='c'?e.target.checked:e.target.value;render();});
$('minPay').addEventListener('input',e=>{state.minPay=Number(e.target.value)||0;render();});
document.querySelectorAll('.chip[data-sec]').forEach(c=>c.addEventListener('click',()=>{
  document.querySelectorAll('.chip[data-sec]').forEach(x=>x.classList.remove('on'));
  c.classList.add('on');state.sec=c.dataset.sec;$('sec').value=c.dataset.sec;render();}));
$('presetStrict').addEventListener('click',()=>{
  state.minPay=15;state.unknownGross=false;state.estimates=false;
  $('minPay').value='15';$('unknownGross').checked=false;$('estimates').checked=false;render();});
$('presetAll').addEventListener('click',()=>{
  state.minPay=0;state.unknownGross=true;state.estimates=true;
  $('minPay').value='0';$('unknownGross').checked=true;$('estimates').checked=true;render();});
render();
/* freshness: índice vivo jobs.json — edad de datos, nuevas desde la última visita,
   y aviso cliclable cuando jobs.json es más reciente que los datos embebidos.
   Sin auto-reload: los filtros/scroll del visitante se conservan hasta que él decide. */
(function(){
  const LS_IDS='jobses_seen_ids_v1',LS_TS='jobses_seen_ts_v1';
  const embedIds=new Set(JOBS.map(j=>j.id).filter(Boolean));
  const fmtAge=ms=>{const m=Math.round(ms/60000);return m<1?'ahora mismo':m<60?('hace '+m+' min'):m<1440?('hace '+Math.round(m/60)+' h'):('hace '+Math.round(m/1440)+' d');};
  function paint(d){
    const el=document.getElementById('freshBadge');if(!el)return;
    const parts=[];
    if(d&&d.generated_at){const gen=Date.parse(d.generated_at);if(Number.isFinite(gen))parts.push('Datos '+fmtAge(Date.now()-gen));}
    let prev=null,prevTs=0;
    try{prev=JSON.parse(localStorage.getItem(LS_IDS)||'null');prevTs=Number(localStorage.getItem(LS_TS)||0);}catch(e){}
    let newVis=0,newEmb=0;
    if(d&&Array.isArray(d.jobs)){
      const cur=d.jobs.map(x=>x[0]).filter(Boolean);
      if(Array.isArray(prev)){const prevSet=new Set(prev);newVis=cur.filter(id=>!prevSet.has(id)).length;}
      newEmb=cur.filter(id=>!embedIds.has(id)).length;
      try{localStorage.setItem(LS_IDS,JSON.stringify(cur.slice(-6000)));localStorage.setItem(LS_TS,String(Date.now()));}catch(e){}
    }
    if(newEmb>0)parts.push('🔄 '+newEmb+' ofertas más nuevas que esta página');
    if(newVis>0)parts.push('🆕 '+newVis+' nuevas desde tu última visita'+(prevTs?(' ('+fmtAge(Date.now()-prevTs)+')'):''));
    if(!parts.length){el.hidden=true;return;}
    el.innerHTML=esc(parts.join(' · '))+(newEmb>0?' · <a href="#" id="freshReload">actualizar</a>':'');
    el.hidden=false;
    const a=document.getElementById('freshReload');
    if(a)a.addEventListener('click',ev=>{ev.preventDefault();location.reload();});
  }
  function load(){fetch('jobs.json?t='+Date.now(),{cache:'no-store'}).then(r=>r.ok?r.json():null).then(paint).catch(()=>{});}
  load();
  setInterval(load,5*60*1000);
  /* Fase 2: botón "Actualizar ahora" -> Cloudflare Worker throttleado (1/hora).
     El meta refresh-worker vacío (sin deployar) deja el botón oculto: degradación elegante. */
  const wk=((document.querySelector('meta[name="refresh-worker"]')||{}).content||'').trim();
  const btn=document.getElementById('refreshBtn');
  if(wk&&btn){
    const base=wk.replace(/\/+$/,'');
    const setBtn=(t,dis)=>{btn.textContent=t;btn.disabled=!!dis;};
    btn.hidden=false;
    fetch(base+'/status',{cache:'no-store'}).then(r=>r.ok?r.json():null).then(s=>{
      if(s&&s.cooldown_remaining_ms>0)setBtn('⏳ Espera '+Math.ceil(s.cooldown_remaining_ms/60000)+' min',true);
    }).catch(()=>{});
    btn.addEventListener('click',()=>{
      setBtn('⏳ Enviando…',true);
      fetch(base+'/refresh',{method:'POST',cache:'no-store'}).then(r=>{
        if(r.status===429){r.json().catch(()=>({})).then(d=>setBtn('⏳ Espera '+Math.ceil((d.retry_after_ms||0)/60000)+' min',true));}
        else if(r.ok){setBtn('⏳ Scrape en cola…',true);}
        else{setBtn('✗ Error '+r.status,false);}
      }).catch(()=>setBtn('✗ Sin conexión',false));
      setTimeout(()=>setBtn('↻ Actualizar ahora',false),60000);
    });
  }
})();
"""


def jobs_index_payload(rows: list[dict], generated_at: str | None = None) -> dict:
    """Índice ligero (id+url por oferta activa) para el badge de novedades de la página.

    Se commitea como data/jobs.json en cada scrape; la página lo fetchea con
    cache-buster y lo compara contra sus datos embebidos y el localStorage.
    """
    return {
        "generated_at": generated_at or dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "total": len(rows),
        "jobs": [[r.get("id"), r.get("url")] for r in rows if r.get("id")],
    }


def _load_report() -> dict:
    try:
        return json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def build(rows: list[dict], history_rows: list[dict] | None = None) -> Path:
    from collections import defaultdict
    import statistics
    from .normalize import CONVENIO_EST, quality, tier_of, title_cluster

    buckets: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in rows:
        if r.get("hourly"):
            buckets[(title_cluster(r["title"]) or r["sector"], tier_of(r["city"]))].append(float(r["hourly"]))
    medians = {k: statistics.median(v) for k, v in buckets.items() if v}

    def _est(r: dict) -> tuple[float | None, str]:
        if r.get("hourly"):
            return None, ""
        cl = title_cluster(r["title"]) or r["sector"]
        tier = tier_of(r["city"])
        if (cl, tier) in medians:
            return round(medians[(cl, tier)], 2), "mediana"
        if (cl, tier) in CONVENIO_EST:
            return CONVENIO_EST[(cl, tier)], "convenio"
        if (r["sector"], tier) in CONVENIO_EST:
            return CONVENIO_EST[(r["sector"], tier)], "convenio"
        return None, ""

    report = _load_report()
    now = dt.datetime.now()
    today = now.strftime("%Y-%m-%d")
    sources = report.get("sources", {})
    ok_sources = sum(1 for s in sources.values() if s.get("ok"))
    total_sources = len(sources) or 9
    warn_sources = [name for name, s in sources.items() if not s.get("ok") or s.get("warnings")]
    new_today = 0

    def _title_fallback(r: dict) -> str:
        t = (r.get("title") or "").strip()
        if t:
            return t
        # ponytail: nunca link invisible si parser falla — slug legible
        try:
            from urllib.parse import unquote
            slug = unquote((r.get("url") or "").rstrip("/").split("/")[-2])
            if slug and len(slug) > 3:
                return slug.replace("-", " ").title()[:80]
        except Exception:
            pass
        return r.get("url") or "Oferta sin título"

    jobs = []
    for r in rows:
        title = _title_fallback(r)
        city = (r.get("city") or "").strip() or extract_city_from_title(title)
        province = (r.get("province") or "").strip() or city
        rinfo = rent_info(city, province)
        raw_hourly = r.get("hourly")
        s_kind = r.get("salary_kind") or ""
        g_status = r.get("gross_status") or (detect_gross_status(r.get("salary_text") or "") if (r.get("salary_text") or "").strip() else "unknown")
        is_verified = (
            s_kind in {"published_hourly", "calculated_verified"}
            and raw_hourly is not None
            and float(raw_hourly) >= MIN_HOURLY
            and g_status != "net"
        )
        hourly_val = round(float(raw_hourly), 2) if is_verified else None
        if is_verified:
            eff = hourly_val
            est = None
            est_src = ""
            score = quality(hourly_val, city, province)
        else:
            r_ctx = {**r, "city": city, "hourly": None}
            eff, est_src = _est(r_ctx)
            est = eff
            score = quality(eff, city, province) if eff else None
            if not s_kind:
                if (r.get("salary_text") or "").strip():
                    s_kind = "estimated"
                elif r.get("source") == "amazon":
                    s_kind = "estimated"
                else:
                    s_kind = "unknown"
        raw_st = (r.get("salary_text") or "").strip()
        if is_verified:
            s_state = "verified_hourly"
        elif r.get("salary_basis") == "legacy_invalidated_missing_evidence":
            s_state = "pending_revalidation"
        elif raw_st and not raw_st.startswith("~"):
            s_state = "published_non_hourly"
        elif s_kind == "estimated" and est is not None:
            s_state = "internal_estimate_only"
        else:
            s_state = "no_salary_extracted"
        h_channel = r.get("hiring_channel") or classify_hiring_channel(
            r.get("source") or "", r.get("company") or "", bool(r.get("direct"))
        )
        is_new = (r.get("first_seen") or "")[:10] == today
        if is_new:
            new_today += 1
        j = {
            "id": r.get("id") or "",
            "title": title, "url": safe_http_url(r.get("url")), "company": r["company"] or "",
            "city": city, "province": province,
            "sector": r["sector"] or "otros", "source": r["source"],
            "housing": bool(r["housing"]), "food": bool(r["food"]),
            "direct": h_channel == "direct", "urgent": bool(r["urgent"]),
            "hiring_channel": h_channel,
            "seen": (r["first_seen"] or "")[:10],
            "hourly": hourly_val,
            "salary_kind": s_kind,
            "salary_state": s_state,
            "gross_status": g_status,
            "salary_basis": r.get("salary_basis") or "",
            "rent_scope": rinfo["scope"],
            "rent_eur": rinfo["rent"],
            "rent_municipal_eligible": rinfo["is_municipal_eligible"],
            "salary_text": r.get("salary_text") or "",
            "monthly_gross_unverified": (
                r["source"] == "feinaactiva" and not is_verified
                and "€/mes brutos" in (r.get("salary_text") or "")
                and "equivalencia €/h no verificable" in (r.get("salary_text") or "")
                and "importes brutos mensuales en conflicto" not in (r.get("salary_text") or "")
            ),
            "checked": r.get("last_seen") or "",
            "est": est if not is_verified else None, "est_src": est_src if est else "",
            "eff": eff if is_verified or est else None,
            "explicit": is_verified,
            "score": score,
            "posted": (r["posted_at"] or "")[:10],
            "new": 1 if is_new else 0,
        }
        jobs.append(j)

    active_urls = {j["url"] for j in jobs}
    history_rows = [
        r for r in (history_rows or [])
        if r.get("source") == "jobandtalent"
        and not r.get("active")
        and safe_http_url(r.get("url")) not in active_urls
    ]
    def _history_item(r: dict) -> str:
        return (
            f'<li><a href="{escape(safe_http_url(r.get("url")), quote=True)}" target="_blank" rel="noopener noreferrer">'
            f'{escape(_title_fallback(r))}</a>'
            f'<span class="meta">{escape(r.get("company") or "JobandTalent")} · '
            f'{escape(r.get("city") or r.get("province") or "España")} · '
            f'Última detección: {escape(str(r.get("last_seen") or "")[:10] or "sin fecha")}</span>'
            f'<span class="score">{escape(r.get("salary_text") or "Salario no indicado")}</span></li>'
        )

    history_items = "".join(_history_item(r) for r in history_rows)
    jobandtalent_history = ""
    if history_rows:
        jobandtalent_history = (
            '<details id="jobandtalentHistory">'
            f'<summary>Ofertas históricas de JobandTalent: {len(history_rows)}</summary>'
            '<p class="note">Ofertas inactivas; no se mezclan con las actuales ni con el corte de 15 €/h.</p>'
            f'<ul>{history_items}</ul></details>'
        )

    latest_snapshot = max((str(r.get("last_seen") or "")[:10] for r in rows if r.get("last_seen")), default="")
    reg_n = len(report.get("sources_registered") or []) or 10
    exec_n = len(report.get("sources_executed") or sources) or total_sources
    res_n = len(report.get("sources_with_last_run_results") or [k for k, s in sources.items() if int(s.get("listed") or 0) > 0])
    active_src_n = len({j["source"] for j in jobs})
    status_bits = [
        f"Snapshot {latest_snapshot}" if latest_snapshot else f"Generado {now.strftime('%Y-%m-%d %H:%M')}",
        f"{len(rows)} activas (14d)",
        f"{report.get('total_jobs', len(rows))} totales",
        f"fuentes: {reg_n} reg · {exec_n} ejec · {res_n} último rastreo · {active_src_n} activas",
    ]
    if warn_sources:
        status_bits.append("⚠ " + ", ".join(warn_sources))
    status_line = " · ".join(status_bits)
    status_json = json.dumps(status_line, ensure_ascii=False).replace("</", "<\\/")

    sectors = sorted({j["sector"] for j in jobs})
    provs = sorted({(j["province"] or j["city"]).title() for j in jobs
                    if (j["province"] or j["city"])})
    chips = '<span class="chip on" data-sec="todos">todo</span>' + "".join(
        f'<span class="chip" data-sec="{escape(s, quote=True)}">{escape(_sec_name(s))}</span>'
        for s in sectors if s in ("hosteleria", "logistica", "comercio", "temporada", "industria", "artes_graficas"))
    source_dates = [str(r.get("last_seen") or "")[:10] for r in rows
                    if r.get("source") == "feinaactiva" and r.get("last_seen")]
    source_credit = ""
    if source_dates:
        checked_at = escape(max(source_dates))
        source_credit = (
            '<div class="source-credit">Fuente: <a href="https://feinaactiva.gencat.cat/">'
            'Generalitat de Catalunya, Departament d\'Empresa i Treball — SOC, Feina Activa</a>. '
            f"Última consulta: {checked_at}.</div>"
        )
    html = _BODY.format(
        snapshot_note=f" Último rastreo: {escape(latest_snapshot)}." if latest_snapshot else f" Generado {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}.",
        status_line=escape(status_line),
        status_json=status_json,
        sec_opts="".join(f'<option value="{escape(s, quote=True)}">{escape(s)}</option>' for s in sectors),
        prov_opts="".join(f'<option value="{escape(p, quote=True)}">{escape(p)}</option>' for p in provs),
        chips=chips,
        source_credit=source_credit,
        jobandtalent_history=jobandtalent_history,
        jobs=json.dumps(jobs, ensure_ascii=False).replace("</", "<\\/"),
        embedded_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        js=_JS,
    )
    OUT.write_text(
        "<!DOCTYPE html>\n<html lang=\"es\"><head>"
        "<meta charset=\"utf-8\"><title>Jobs España — Salario bruto €/h vs. alquiler local</title>"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<meta name=\"refresh-worker\" content=\"\">"
        "<meta name=\"description\" content=\"Ofertas reales en España ordenadas por €/h bruto y ratio frente al coste de una habitación local. Actualización horaria, sin registro.\">"
        "<meta property=\"og:type\" content=\"website\">"
        "<meta property=\"og:url\" content=\"https://mgnumx.github.io/jobs-es/\">"
        "<meta property=\"og:title\" content=\"Jobs España — Salario bruto €/h vs. alquiler local\">"
        "<meta property=\"og:description\" content=\"Ofertas reales en España ordenadas por €/h bruto y ratio frente al coste de una habitación local. Actualización horaria, sin registro.\">"
        "<meta property=\"og:image\" content=\"https://mgnumx.github.io/jobs-es/og-preview.png\">"
        "<meta name=\"twitter:card\" content=\"summary_large_image\">"
        "<link rel=\"preconnect\" href=\"https://fonts.googleapis.com\">"
        "<link rel=\"preconnect\" href=\"https://fonts.gstatic.com\" crossorigin>"
        "<link rel=\"stylesheet\" href=\"https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap\">"
        f"<style>{_CSS}</style></head><body>{html}</body></html>",
        encoding="utf-8",
    )
    return OUT


def _sec_name(s: str) -> str:
    return {"hosteleria": "Hostelería", "logistica": "Logística",
            "comercio": "Comercio", "temporada": "Temporada",
            "industria": "Industria", "artes_graficas": "Artes gráficas"}.get(s, s)
