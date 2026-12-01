"""Panel "Mi día": a visual dashboard (local HTML with inline SVG charts) of today and the history.

It reads only local files (bitácora, daily plan, sessions, Claude's evaluations) and writes
~/.local/share/vigilante/panel.html, which opens in the browser. Nothing leaves the PC.

    uv run python -m vigilante.panel            # generate
    uv run python -m vigilante.panel --abrir    # generate and open
"""

import datetime
import glob
import json
import os
import subprocess
import sys

from . import config as cfgmod

BASE = os.path.expanduser("~/.local/share/vigilante")
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SALIDA = os.path.join(BASE, "panel.html")
DIAS_HISTORIAL = 14


def _json(ruta):
    try:
        with open(ruta) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


INACTIVO_S = 120   # no keyboard/mouse for 2+ min = PC idle (unless a fullscreen video)
NAVEGADORES = ("google-chrome", "chromium", "firefox", "brave", "vivaldi")
SITIOS = [("youtube music", "YouTube Music"), ("youtube", "YouTube"), ("whatsapp", "WhatsApp"),
          ("instagram", "Instagram"), ("meet", "Google Meet"), ("gmail", "Gmail"), ("google docs", "Google Docs"),
          ("google drive", "Google Drive"), ("wikipedia", "Wikipedia"), ("chatgpt", "ChatGPT"),
          ("claude", "Claude"), ("github", "GitHub"), ("stack overflow", "Stack Overflow"), ("reddit", "Reddit"),
          ("twitch", "Twitch"), ("netflix", "Netflix"), ("mercadolibre", "Mercado Libre"), ("tiktok", "TikTok"),
          ("lev.", "LEV (campus)"), ("aula virtual", "Aula virtual"), ("new tab", "Pestaña nueva")]
APPS = {"foot": "Terminal (foot)", "kitty": "Terminal (kitty)", "com.microsoft.vscode": "VS Code", "code": "VS Code",
        "superproductivity": "Super Productivity", "obsidian": "Obsidian", "org.kde.okular": "Okular (PDF)",
        "org.pwmt.zathura": "Zathura (PDF)", "org.kde.dolphin": "Archivos", "steam": "Steam", "discord": "Discord",
        "vigilante-app": "Vigilante"}


def etiqueta(m):
    """What was on screen: the app, or the site for a browser window."""
    clase = (m.get("c") or "").lower()
    titulo = m.get("w") or ""
    if clase in NAVEGADORES or "chrome" in clase or "firefox" in clase:
        t = titulo
        for sufijo in (" - Google Chrome", " — Mozilla Firefox", " - Mozilla Firefox", " - Chromium"):
            if t.endswith(sufijo):
                t = t[:-len(sufijo)]
        bajo = t.lower()
        if bajo.startswith("vigilante"):
            return "Vigilante (panel Mi día)"
        for clave, nombre in SITIOS:
            if clave in bajo:
                return nombre
        partes = [x.strip() for x in t.split(" - ") if x.strip()]
        return (partes[-1] if partes else "Navegador")[:40]
    if not clase:
        return "Escritorio"
    if clase.startswith("vigilante"):
        return "Vigilante (app, popups, evaluación)"
    if clase in APPS:
        return APPS[clase]
    # Reverse-domain classes (md.obsidian.Obsidian, io.missioncenter.MissionCenter): keep the last part
    nombre = m.get("c").split(".")[-1]
    return nombre[:1].upper() + nombre[1:]


def tiempo_pantalla(fecha):
    """From the raw samples of a day: minutes per app/site while in use, and idle minutes."""
    ruta = os.path.join(BASE, "bitacora", "crudo", fecha + ".jsonl")
    if not os.path.exists(ruta):
        return None
    paso = 5
    por = {}
    activo = 0
    inactivo = 0
    with open(ruta) as f:
        for linea in f:
            try:
                m = json.loads(linea)
            except json.JSONDecodeError:
                continue
            viendo = m.get("fs") and any(x in (m.get("w") or "").lower() for x in ("youtube", "netflix", "twitch"))
            if m.get("i", 0) >= INACTIVO_S and not viendo:
                inactivo = inactivo + paso
            else:
                activo = activo + paso
                k = etiqueta(m)
                por[k] = por.get(k, 0) + paso
    apps = sorted(({"nombre": k, "min": round(v / 60)} for k, v in por.items()), key=lambda x: -x["min"])
    return {"activo": round(activo / 60), "inactivo": round(inactivo / 60), "apps": [a for a in apps if a["min"] >= 1]}


def datos(cfg):
    from . import bitacora
    hoy = datetime.date.today()
    # Today: refresh the bitácora summary so the panel is up to date
    bitacora.resumir(hoy.isoformat(), cfg)
    dias = []
    for i in range(DIAS_HISTORIAL - 1, -1, -1):
        f = (hoy - datetime.timedelta(days=i)).isoformat()
        r = _json(os.path.join(BASE, "bitacora", "dias", f + ".json"))
        dias.append({"fecha": f, "totales": (r or {}).get("totales_min", {})})
    # Start at the first day with data, but show at least 7 days
    primero = 0
    while primero < len(dias) - 7 and not dias[primero]["totales"]:
        primero = primero + 1
    dias = dias[primero:]
    resumen_hoy = _json(os.path.join(BASE, "bitacora", "dias", hoy.isoformat() + ".json")) or {}
    # Screen time per day: exact from raw samples (kept 7 days), else from the daily summary
    pantalla_dias = []
    for d in dias:
        t = tiempo_pantalla(d["fecha"])
        if t is None:
            tot = d["totales"]
            t = {"activo": sum(v for k, v in tot.items() if k != "ausente"), "inactivo": tot.get("ausente", 0),
                 "apps": []}
        pantalla_dias.append({"fecha": d["fecha"], "activo": t["activo"], "inactivo": t["inactivo"],
                              "top": t["apps"][:3]})
    plan = _json(os.path.join(BASE, "plan_diario.json")) or {"dias": {}, "deuda_min": 0}
    plan_hoy = _json(os.path.expanduser("~/.local/state/vigilante/plan_hoy.json")) or {}

    # Claude's evaluations and when the next one is
    ecfg = cfg.get("evaluacion_periodica", {})
    cada = ecfg.get("cada_dias", 3)
    ultima = _json(os.path.join(BASE, "evaluaciones", "ultima.json"))
    evaluaciones = []
    for ruta in sorted(glob.glob(os.path.join(BASE, "evaluaciones", "20*.json")))[-6:]:
        e = _json(ruta)
        if e:
            evaluaciones.append({"fecha": e["fecha"], "nota": e["nota"], "honestidad": e["honestidad"],
                                 "piso": e["piso_min_diario"]})
    cerrados = sum(1 for d in plan["dias"].values() if d.get("cerrado") and d.get("resultado") != "libre")
    from .evaluacion_periodica import vencimiento
    vence = vencimiento(cfg, plan)
    if vence is not None:
        fecha = vence.date()
        nota_proxima = "si la PC está apagada a esa hora, corre apenas la prendas"
    elif ultima:
        proxima = (datetime.date.fromisoformat(ultima["fecha"]) + datetime.timedelta(days=cada)).isoformat()
        fecha = datetime.date.fromisoformat(proxima)
        nota_proxima = "cada %d días" % cada
    else:
        faltan = max(0, cada - cerrados)
        fecha = hoy + datetime.timedelta(days=faltan)
        nota_proxima = "la primera: cuando haya %d días de plan cerrados" % cada
    dia_sem = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"][fecha.weekday()]
    texto_proxima = "%s %s · %s" % (dia_sem, fecha.strftime("%d/%m"), ecfg.get("hora", "21:00"))

    # Watcher sessions (last 10, without tests)
    sesiones = []
    for carpeta in sorted(glob.glob(os.path.join(RAIZ, "sesiones", "20*")))[-40:]:
        nombre = os.path.basename(carpeta)
        if "Prueba" in nombre:
            continue
        est = _json(os.path.join(carpeta, "estadisticas.json")) or {}
        ev = _json(os.path.join(carpeta, "evaluacion_resultado.json")) or {}
        ver = est.get("veredictos", {})
        total = sum(ver.values()) + est.get("salteos", 0)
        pct = round(100 * (ver.get("concentrado", 0) + est.get("salteos", 0)) / total) if total else None
        sesiones.append({"fecha": nombre[:10], "hora": nombre[11:13] + ":" + nombre[13:15],
                         "materia": nombre[16:].replace("-", " ")[:60], "concentrado": pct,
                         "nota": ev.get("nota"), "plan": est.get("plan_resumen", ""),
                         "trampas": est.get("trampas", 0),
                         "tokens": est.get("tokens_in", 0) + est.get("tokens_out", 0),
                         "reporte": "file://" + os.path.join(carpeta, "reporte.md")})
    sesiones = sesiones[-10:]

    plan_dias = []
    for d in dias:
        p = plan["dias"].get(d["fecha"])
        plan_dias.append({"fecha": d["fecha"], "objetivo": (p or {}).get("objetivo"), "hecho": (p or {}).get("hecho"),
                          "resultado": (p or {}).get("resultado")})
    desde = cfg.get("plan_diario", {}).get("desde", "")
    while len(plan_dias) > 7 and plan_dias[0]["fecha"] < desde:
        plan_dias.pop(0)
    if plan_hoy.get("fecha") == hoy.isoformat():
        plan_dias[-1].update({"objetivo": plan_hoy.get("objetivo"), "hecho": plan_hoy.get("hecho"),
                              "resultado": "en curso"})

    return {
        "generado": datetime.datetime.now().strftime("%d/%m/%Y %H:%M"),
        "hoy": hoy.isoformat(),
        "plan_hoy": plan_hoy,
        "desde": cfg.get("plan_diario", {}).get("desde", ""),
        "deuda": plan.get("deuda_min", 0),
        "resumen_hoy": resumen_hoy,
        "pantalla_hoy": tiempo_pantalla(hoy.isoformat()) or {"activo": 0, "inactivo": 0, "apps": []},
        "pantalla_dias": pantalla_dias,
        "dias": dias,
        "plan_dias": plan_dias,
        "ultima_eval": ultima,
        "evaluaciones": evaluaciones,
        "proxima_eval": texto_proxima,
        "proxima_nota": nota_proxima,
        "sesiones": sesiones,
    }


PLANTILLA = r"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<title>Vigilante · Mi día</title>
<style>
.viz-root{color-scheme:dark;--surface-0:#111110;--surface-1:#1a1a19;--surface-2:#242422;--line:#3a3a37;
 --text-primary:#f0efec;--text-secondary:#c3c2b7;--text-muted:#8f8e86;
 --s-estudio:#3987e5;--s-ocio:#d95926;--s-musica:#199e70;--s-muerto:#c98500;--s-otro:#d55181;--s-ausente:#5a5953;
 --good:#0ca30c;--warn:#c98500;--bad:#e66767}
@media (prefers-color-scheme: light){:root:where(:not([data-theme="dark"])) .viz-root{color-scheme:light;
 --surface-0:#f4f3ef;--surface-1:#fcfcfb;--surface-2:#efeee9;--line:#d6d5cf;
 --text-primary:#0b0b0b;--text-secondary:#52514e;--text-muted:#7d7c77;
 --s-estudio:#2a78d6;--s-ocio:#eb6834;--s-musica:#1baf7a;--s-muerto:#eda100;--s-otro:#e87ba4;--s-ausente:#b9b8b2;
 --good:#008300;--warn:#b37a00;--bad:#c93837}}
*{box-sizing:border-box}
body{margin:0;font:15px/1.45 "Noto Sans",system-ui,sans-serif;background:#111110}
@media (prefers-color-scheme: light){body{background:#f4f3ef}}
.viz-root{max-width:1180px;margin:0 auto;padding:28px 24px 60px;color:var(--text-primary);background:var(--surface-0)}
td,th{white-space:nowrap}td.wrap{white-space:normal}
h1{font-size:26px;margin:0 0 4px}h2{font-size:17px;margin:0 0 12px;font-weight:650}
.sub{color:var(--text-muted);font-size:13px}
.grid{display:grid;gap:16px}.g4{grid-template-columns:repeat(4,1fr)}.g2{grid-template-columns:1.4fr 1fr}
@media (max-width:900px){.g4{grid-template-columns:repeat(2,1fr)}.g2{grid-template-columns:1fr}}
.card{background:var(--surface-1);border:1px solid var(--line);border-radius:12px;padding:16px 18px}
.tile .lbl{color:var(--text-secondary);font-size:13px}.tile .big{font-size:30px;font-weight:700;margin-top:2px}
.tile .note{color:var(--text-muted);font-size:12.5px;margin-top:2px}
.bar{height:12px;background:var(--surface-2);border-radius:6px;position:relative;margin-top:10px;overflow:visible}
.bar>i{position:absolute;left:0;top:0;bottom:0;border-radius:6px;background:var(--s-estudio)}
.bar>b{position:absolute;top:-4px;bottom:-4px;width:2px;background:var(--text-secondary)}
.legend{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:13px;color:var(--text-secondary);margin:4px 0 10px}
.legend span{display:inline-flex;align-items:center;gap:6px}.sw{width:11px;height:11px;border-radius:3px;display:inline-block}
svg text{fill:var(--text-muted);font-size:11.5px}
.tip{position:fixed;pointer-events:none;background:var(--surface-2);border:1px solid var(--line);color:var(--text-primary);
 padding:7px 10px;border-radius:8px;font-size:13px;box-shadow:0 4px 18px #0006;display:none;max-width:340px;z-index:9}
table{width:100%;border-collapse:collapse;font-size:13.5px}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line)}
th{color:var(--text-secondary);font-weight:600}td.n{text-align:right;font-variant-numeric:tabular-nums}
a{color:var(--s-estudio)}
.pill{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;border:1px solid var(--line)}
.ok{color:var(--good)}.warn{color:var(--warn)}.bad{color:var(--bad)}
.mom{display:flex;gap:10px;padding:7px 0;border-bottom:1px solid var(--line);font-size:13.5px}.mom:last-child{border:0}
.mom .h{color:var(--text-muted);min-width:44px}
details summary{cursor:pointer;color:var(--text-secondary);font-size:13px;margin-top:8px}
</style></head>
<body><div class="viz-root">
<h1>👁 Mi día</h1><div class="sub" id="gen"></div>
<div class="grid g4" style="margin-top:18px" id="tiles"></div>
<div class="grid g2" style="margin-top:16px">
 <div class="card"><h2>Hoy, hora por hora</h2><div class="legend" id="leg1"></div><div id="timeline"></div>
  <div class="sub" id="tl-note" style="margin-top:6px"></div></div>
 <div class="card"><h2>Ocio y tiempo muerto de hoy</h2><div id="momentos"></div></div>
</div>
<div class="grid g2" style="margin-top:16px">
 <div class="card"><h2>Tiempo en pantalla hoy (por app y sitio)</h2>
  <div class="sub" style="margin-bottom:10px">Minutos en primer plano mientras usabas la PC. Sin adivinar categorías.</div>
  <div id="apps"></div></div>
 <div class="card"><h2>La PC hoy</h2><div id="pc"></div></div>
</div>
<div class="card" style="margin-top:16px"><h2>Días anteriores: PC en uso vs inactiva</h2>
 <div class="legend"><span><i class="sw" style="background:var(--s-estudio)"></i>en uso</span>
 <span><i class="sw" style="background:var(--s-ausente)"></i>inactiva (prendida sin tocar)</span></div><div id="hist"></div>
 <details><summary>Ver como tabla</summary><div id="hist-tabla"></div></details></div>
<div class="grid g2" style="margin-top:16px">
 <div class="card"><h2>Plan diario: estudio verificado vs objetivo</h2>
  <div class="legend"><span><i class="sw" style="background:var(--s-estudio)"></i>verificado</span>
  <span><i class="sw" style="background:var(--text-secondary);width:14px;height:3px;border-radius:1px"></i>objetivo</span></div>
  <div id="plan"></div></div>
 <div class="card"><h2>Evaluación de Claude</h2><div id="eval"></div></div>
</div>
<div class="card" style="margin-top:16px"><h2>Sesiones del vigilante</h2><div id="sesiones"></div></div>
</div>
<div class="tip" id="tip"></div>
<script>
const D = __DATOS__;
const CATS = [["estudio","📚 estudio"],["ocio","📺 ocio"],["musica","🎵 música"],["muerto","🌀 tiempo muerto"],["otro","💻 otro"]];
const tip = document.getElementById("tip");
function showTip(e, html){tip.innerHTML=html;tip.style.display="block";tip.style.left=Math.min(e.clientX+14,innerWidth-360)+"px";tip.style.top=(e.clientY+14)+"px";}
function hideTip(){tip.style.display="none";}
function el(tag, attrs, parent){const n=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const k in attrs)n.setAttribute(k,attrs[k]);if(parent)parent.appendChild(n);return n;}
function fmt(m){if(m==null)return "—";const h=Math.floor(m/60),r=m%60;return h?(h+" h "+(r?r+" min":"")):(m+" min");}
function legend(id, withAusente){const L=document.getElementById(id);for(const [k,n] of CATS)L.innerHTML+=`<span><i class="sw" style="background:var(--s-${k})"></i>${n}</span>`;
 if(withAusente)L.innerHTML+=`<span><i class="sw" style="background:var(--s-ausente)"></i>💤 ausente</span>`;}
document.getElementById("gen").textContent = "Actualizado " + D.generado + " · todo se calcula en tu PC";

// ---------- tiles
(function(){
 const p=D.plan_hoy||{}, t=document.getElementById("tiles"), T=(D.resumen_hoy||{}).totales_min||{};
 let plan;
 if(D.hoy < D.desde){plan=`<div class="lbl">Plan de hoy</div><div class="big">Libre</div><div class="note">el plan arranca el ${D.desde}</div>`;}
 else if(!p.objetivo){plan=`<div class="lbl">Plan de hoy</div><div class="big">Libre</div><div class="note">sin objetivo para este día</div>`;}
 else{const pct=Math.min(100,100*p.hecho/p.objetivo), esp=Math.min(100,100*(p.esperado||0)/p.objetivo);
  const est=p.hecho>=p.objetivo?'<span class="ok">✔ cumplido</span>':(p.hecho>=(p.esperado||0)?'<span class="warn">● al día</span>':'<span class="bad">▲ atrasado</span>');
  plan=`<div class="lbl">Plan de hoy · ${est}</div><div class="big">${p.hecho} / ${p.objetivo} min</div>
  <div class="bar" title="la rayita es lo que deberías llevar a esta hora"><i style="width:${pct}%"></i><b style="left:${esp}%"></b></div>
  <div class="note">a esta hora deberías llevar ~${p.esperado} · límite ${p.limite}</div>`;}
 t.innerHTML += `<div class="card tile">${plan}</div>`;
 t.innerHTML += `<div class="card tile"><div class="lbl">Deuda y racha</div><div class="big">${p.deuda||0} min</div><div class="note">deuda incluida hoy · racha ${p.racha||0} día${(p.racha||0)==1?"":"s"} 🔥</div></div>`;
 const P=D.pantalla_hoy||{}, top=(P.apps||[])[0];
 t.innerHTML += `<div class="card tile"><div class="lbl">Pantalla hoy</div><div class="big">${fmt(P.activo||0)}</div><div class="note">en uso · inactiva ${fmt(P.inactivo||0)}${top?(" · más usado: "+top.nombre):""}</div></div>`;
 const u=D.ultima_eval;
 t.innerHTML += `<div class="card tile"><div class="lbl">Próxima evaluación de Claude</div><div class="big" style="font-size:24px">${D.proxima_eval}</div>
  <div class="note">${u?("última: "+u.nota+"/10 · piso "+u.piso_min_diario+" min/día"):D.proxima_nota}</div></div>`;
})();

// ---------- timeline of today
(function(){
 legend("leg1", true);
 let B=((D.resumen_hoy||{}).bloques||[]).slice(), box=document.getElementById("timeline");
 // PC left on overnight: drop the "away" blocks at the start and the end of the day
 // also a long away block (90+ min) with almost no activity before it (a tiny block right after midnight)
 let activo=0;
 for(let i=0;i<B.length;i++){ if(B[i].cat==="ausente"&&B[i].min>=90&&activo<20){B=B.slice(i+1);activo=0;i=-1;continue;}
   if(B[i].cat!=="ausente")activo+=B[i].min; if(activo>=20)break; }
 while(B.length&&B[0].cat==="ausente")B.shift(); while(B.length&&B[B.length-1].cat==="ausente")B.pop();
 if(!B.length){box.innerHTML='<div class="sub">Todavía no hay datos de hoy.</div>';return;}
 const toMin=s=>{const [h,m]=s.split(":").map(Number);return h*60+m;};
 let ini=Math.floor(toMin(B[0].inicio)/60)*60, fin=Math.ceil((toMin(B[B.length-1].fin)+1)/60)*60; if(fin-ini<120)fin=ini+120;
 const W=640,H=86,pad=8, x=m=>pad+(m-ini)/(fin-ini)*(W-2*pad);
 const s=el("svg",{viewBox:`0 0 ${W} ${H}`,width:"100%"},box);
 for(let h=ini;h<=fin;h+=60){el("line",{x1:x(h),x2:x(h),y1:8,y2:58,stroke:"var(--line)","stroke-width":1},s);
  const tx=el("text",{x:x(h),y:76,"text-anchor":"middle"},s);tx.textContent=String(h/60).padStart(2,"0")+"h";}
 for(const b of B){const a=x(toMin(b.inicio)), w=Math.max(2,x(toMin(b.fin)+1)-a-2);
  const r=el("rect",{x:a,y:14,width:w,height:38,rx:4,fill:`var(--s-${b.cat})`},s);
  r.addEventListener("mousemove",e=>showTip(e,`<b>${b.inicio}–${b.fin}</b> · ${b.cat} · ${b.min} min<br><span class="sub">${(b.principal||[]).slice(0,2).join("<br>")}</span>`));
  r.addEventListener("mouseleave",hideTip);}
 document.getElementById("tl-note").textContent="Pasá el mouse por cada bloque para ver qué estabas haciendo.";
})();

// ---------- leisure / dead-time moments
(function(){
 const M=(D.resumen_hoy||{}).momentos||[], box=document.getElementById("momentos");
 if(!M.length){box.innerHTML='<div class="sub">Nada de 5 minutos o más. Bien.</div>';return;}
 for(const m of M){box.innerHTML+=`<div class="mom"><span class="h">${m.hora}</span><span><i class="sw" style="background:var(--s-${m.cat})"></i></span>
  <span><b>${m.cat} · ${m.min} min</b><br><span class="sub">${(m.que||[]).map(x=>x.slice(0,60)).join(" / ")}<br>antes: ${m.antes||"—"}</span></span></div>`;}
})();

// ---------- days: in use vs idle (top apps in the tooltip)
(function(){
 const box=document.getElementById("hist"), days=D.pantalla_dias;
 const tot=days.map(d=>d.activo+d.inactivo); const maxV=Math.max(60,...tot);
 const step=60*Math.ceil(maxV/60/4); const top=step*Math.ceil(maxV/step);
 const W=1100,H=250,L=44,R=8,T=10,Bm=34, cw=(W-L-R)/days.length, bw=Math.min(46,cw*0.62);
 const y=v=>T+(H-T-Bm)*(1-v/top), s=el("svg",{viewBox:`0 0 ${W} ${H}`,width:"100%"},box);
 for(let v=0;v<=top;v+=step){el("line",{x1:L,x2:W-R,y1:y(v),y2:y(v),stroke:"var(--line)","stroke-width":v?1:1.5,"stroke-dasharray":v?"2 4":""},s);
  const t=el("text",{x:L-6,y:y(v)+4,"text-anchor":"end"},s);t.textContent=v?(v/60)+"h":"0";}
 days.forEach((d,i)=>{const cx=L+cw*i+cw/2;
  const apps=(d.top||[]).map(a=>a.nombre+" "+fmt(a.min)).join("<br>")||"<span class='sub'>(detalle por app: solo los últimos 7 días)</span>";
  const tipTxt=`<b>${d.fecha}</b><br>en uso ${fmt(d.activo)} · inactiva ${fmt(d.inactivo)}<br>${apps}`;
  const segs=[["activo","var(--s-estudio)"],["inactivo","var(--s-ausente)"]]; let acc=0;
  segs.forEach(([k,c])=>{const v=d[k]; if(!v)return; const y1=y(acc+v), y0=y(acc);
   const r=el("rect",{x:cx-bw/2,y:y1,width:bw,height:Math.max(1,y0-y1-2),rx:(acc+v===tot[i])?4:0,fill:c},s);
   r.addEventListener("mousemove",e=>showTip(e,tipTxt)); r.addEventListener("mouseleave",hideTip); acc+=v;});
  const lab=el("text",{x:cx,y:H-14,"text-anchor":"middle"},s); const f=new Date(d.fecha+"T12:00");
  lab.textContent=["dom","lun","mar","mié","jue","vie","sáb"][f.getDay()]+" "+d.fecha.slice(8);
  if(d.fecha===D.hoy)lab.setAttribute("style","fill:var(--text-primary);font-weight:700");});
 let t='<table><tr><th>Día</th><th>En uso</th><th>Inactiva</th><th>Encendida</th><th>Lo más usado</th></tr>';
 days.forEach((d,i)=>{t+=`<tr><td>${d.fecha}</td><td class="n">${fmt(d.activo)}</td><td class="n">${fmt(d.inactivo)}</td><td class="n">${fmt(tot[i])}</td><td class="wrap">${(d.top||[]).map(a=>a.nombre).join(", ")}</td></tr>`;});
 document.getElementById("hist-tabla").innerHTML=t+"</table>";
})();

// ---------- today's screen time per app/site (one series: horizontal bars, labeled)
(function(){
 const P=D.pantalla_hoy||{}, A=(P.apps||[]).slice(0,14), box=document.getElementById("apps");
 if(!A.length){box.innerHTML='<div class="sub">Todavía no hay datos de hoy.</div>';return;}
 const maxV=Math.max(...A.map(a=>a.min)); const rowH=26, W=640, L=170, R=70, H=A.length*rowH+6;
 const s=el("svg",{viewBox:`0 0 ${W} ${H}`,width:"100%"},box);
 A.forEach((a,i)=>{const yy=i*rowH+4, w=Math.max(3,(W-L-R)*a.min/maxV);
  const n=el("text",{x:L-10,y:yy+15,"text-anchor":"end"},s); n.textContent=a.nombre.length>24?a.nombre.slice(0,23)+"…":a.nombre;
  n.setAttribute("style","fill:var(--text-secondary);font-size:12.5px");
  const r=el("rect",{x:L,y:yy+3,width:w,height:rowH-10,rx:4,fill:"var(--s-estudio)"},s);
  r.addEventListener("mousemove",e=>showTip(e,`<b>${a.nombre}</b><br>${fmt(a.min)} en pantalla hoy`)); r.addEventListener("mouseleave",hideTip);
  const v=el("text",{x:L+w+8,y:yy+15},s); v.textContent=fmt(a.min); v.setAttribute("style","fill:var(--text-primary);font-size:12.5px");});
})();

// ---------- the PC today: on / in use / idle
(function(){
 const P=D.pantalla_hoy||{}, box=document.getElementById("pc"), on=(P.activo||0)+(P.inactivo||0);
 const pu=on?Math.round(100*(P.activo||0)/on):0;
 box.innerHTML=`<div class="tile"><div class="lbl">Encendida (con la bitácora corriendo)</div><div class="big">${fmt(on)}</div></div>
  <div class="bar" style="height:16px;margin:12px 0 8px"><i style="width:${pu}%"></i></div>
  <div class="legend"><span><i class="sw" style="background:var(--s-estudio)"></i>en uso ${fmt(P.activo||0)} (${pu}%)</span>
  <span><i class="sw" style="background:var(--s-ausente)"></i>inactiva ${fmt(P.inactivo||0)}</span></div>
  <div class="sub">Inactiva = prendida sin teclado ni mouse por más de 2 min (un video a pantalla completa cuenta como en uso).
  Las horas con la PC apagada o suspendida no cuentan.</div>`;
 document.querySelector("#pc .bar").style.background="var(--s-ausente)";
})();

// ---------- plan: verified vs target
(function(){
 const P=D.plan_dias, box=document.getElementById("plan");
 const maxV=Math.max(60,...P.map(p=>Math.max(p.objetivo||0,p.hecho||0))); const top=60*Math.ceil(maxV/60);
 const W=640,H=220,L=40,R=8,T=10,Bm=30, cw=(W-L-R)/P.length, bw=Math.min(28,cw*0.55);
 const y=v=>T+(H-T-Bm)*(1-v/top), s=el("svg",{viewBox:`0 0 ${W} ${H}`,width:"100%"},box);
 for(let v=0;v<=top;v+=60){el("line",{x1:L,x2:W-R,y1:y(v),y2:y(v),stroke:"var(--line)","stroke-dasharray":v?"2 4":""},s);
  const t=el("text",{x:L-6,y:y(v)+4,"text-anchor":"end"},s);t.textContent=v/60+"h";}
 P.forEach((p,i)=>{const cx=L+cw*i+cw/2;
  if(p.hecho){const r=el("rect",{x:cx-bw/2,y:y(p.hecho),width:bw,height:Math.max(1,y(0)-y(p.hecho)),rx:4,fill:"var(--s-estudio)"},s);
   r.addEventListener("mousemove",e=>showTip(e,`<b>${p.fecha}</b><br>verificado ${fmt(p.hecho)} de ${fmt(p.objetivo)}<br>${p.resultado||""}`));r.addEventListener("mouseleave",hideTip);}
  if(p.objetivo){el("line",{x1:cx-bw/2-4,x2:cx+bw/2+4,y1:y(p.objetivo),y2:y(p.objetivo),stroke:"var(--text-secondary)","stroke-width":2.5,"stroke-linecap":"round"},s);}
  if(i%2===P.length%2||P.length<8){const lab=el("text",{x:cx,y:H-10,"text-anchor":"middle"},s);lab.textContent=p.fecha.slice(8)+"/"+p.fecha.slice(5,7);}});
})();

// ---------- Claude's evaluation
(function(){
 const u=D.ultima_eval, box=document.getElementById("eval");
 let h=`<div class="sub">Próxima: <b style="color:var(--text-primary)">${D.proxima_eval}</b>. Mira tu estudio verificado y lo que cambiaste en SP y en la config, y fija un piso que no podés bajar.</div>`;
 if(u){const cls=u.honestidad==="bien"?"ok":(u.honestidad==="trampa"?"bad":"warn");
  h+=`<div style="margin-top:12px;font-size:28px;font-weight:700">${u.nota}/10 <span class="pill ${cls}">honestidad: ${u.honestidad}</span></div>
  <div class="sub">${u.fecha} · ${u.modelo} · piso ${u.piso_min_diario} min por día hábil</div><p>${u.mensaje}</p>`;
  if((u.trampas||[]).length)h+=`<details open><summary>Trampas detectadas (${u.trampas.length})</summary>`+u.trampas.map(t=>`<div class="mom"><span>⚠</span><span><b>${t.que}</b><br><span class="sub">${t.evidencia}</span></span></div>`).join("")+`</details>`;}
 else h+=`<p class="sub">Todavía no hubo ninguna evaluación.</p>`;
 if((D.evaluaciones||[]).length>1)h+=`<table style="margin-top:10px"><tr><th>Fecha</th><th>Nota</th><th>Honestidad</th><th>Piso</th></tr>`+D.evaluaciones.map(e=>`<tr><td>${e.fecha}</td><td class="n">${e.nota}</td><td>${e.honestidad}</td><td class="n">${e.piso}</td></tr>`).join("")+`</table>`;
 box.innerHTML=h;
})();

// ---------- sessions
(function(){
 const S=D.sesiones, box=document.getElementById("sesiones");
 if(!S.length){box.innerHTML='<div class="sub">Todavía no hay sesiones.</div>';return;}
 let t='<table><tr><th>Fecha</th><th>Hora</th><th>Materia / tarea</th><th>Concentrado</th><th>Nota</th><th>Trampas</th><th>Plan</th><th></th></tr>';
 for(const s of S.slice().reverse()){const c=s.concentrado==null?"—":s.concentrado+"%";
  const cls=s.concentrado==null?"":(s.concentrado>=80?"ok":(s.concentrado>=50?"warn":"bad"));
  t+=`<tr><td>${s.fecha}</td><td>${s.hora}</td><td class="wrap">${s.materia}</td><td class="n ${cls}">${c}</td><td class="n">${s.nota??"—"}</td><td class="n">${s.trampas||0}</td><td class="sub wrap">${s.plan||""}</td><td><a href="${s.reporte}">reporte</a></td></tr>`;}
 box.innerHTML=t+"</table>";
})();
</script></body></html>"""


def generar(cfg=None):
    if cfg is None:
        cfg = cfgmod.cargar()
    d = datos(cfg)
    html = PLANTILLA.replace("__DATOS__", json.dumps(d, ensure_ascii=False).replace("</", "<\\/"))
    os.makedirs(BASE, exist_ok=True)
    with open(SALIDA, "w") as f:
        f.write(html)
    return SALIDA


if __name__ == "__main__":
    ruta = generar()
    print(ruta)
    if "--abrir" in sys.argv:
        subprocess.Popen(["xdg-open", ruta], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
