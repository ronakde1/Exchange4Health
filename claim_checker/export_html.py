"""Write output/claim_review.html: a single self-contained page (no server, no install,
works offline) for demo back-up or sharing with someone who can't run Python.

Read-only: decisions are recorded in the Flask app (app.py), which keeps the audit log.
Run:  python export_html.py
"""
import json
from collections import Counter

import evaluate
from engine import DATA, FLAG_TEXT, OUT, PAYER_NAMES, RULE_SOURCES, load_claims, simulate
from predict import SEVERITY, route_for


def build():
    hist = load_claims(DATA / "claims_history.csv")
    pending = load_claims(DATA / "claims_to_check.csv")
    res = simulate(hist, pending)
    rows = []
    for c in pending:
        code, v, flags = res[c["claim_id"]]
        route = route_for(v, flags)
        rows.append({
            "id": c["claim_id"], "agency": c["agency_id"], "payer": PAYER_NAMES[c["payer"]],
            "patient": c["patient_id"], "service": c["service_code"], "modifier": c["modifier"],
            "dos": c["dos"].isoformat(), "dow": c["dos"].strftime("%A"), "submitted": c["submitted"].isoformat(),
            "units": c["units"], "amount": float(c["billed_amount"]), "auth": c["auth_id"], "freq": c["frequency_code"],
            "status": "denied" if code else "paid", "code": code or "", "route": route, "tier": route.split(" ")[0],
            "checks": [{"code": k, "text": t, "source": RULE_SOURCES[k], "reported": k == code} for k, t in v.items()],
            "flags": [{"flag": f, "text": FLAG_TEXT[f]} for f in flags],
        })
    rows.sort(key=lambda r: (SEVERITY.index(r["tier"]), -r["amount"]))
    m = evaluate.metrics(evaluate.run_out_of_time())
    summary = {
        "exact": m["exact"], "n": m["n"], "precision": m["precision"], "false_clear": m["false_clear"],
        "tiers": Counter(r["tier"] for r in rows), "flags": Counter(f["flag"] for r in rows for f in r["flags"]),
        "at_risk": sum(r["amount"] for r in rows if r["code"]),
    }
    # JSON is embedded in a <script> block: escape "</" so data can never close the tag.
    payload = json.dumps({"rows": rows, "summary": summary}).replace("</", "<\\/")
    html = TEMPLATE.replace("__DATA__", payload)
    path = OUT / "claim_review.html"
    path.write_text(html)
    return path


TEMPLATE = r"""<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>Claim Check (offline)</title>
<style>
body{font-family:-apple-system,Segoe UI,sans-serif;margin:0;background:#f6f7f9;color:#1d2433}
header{background:#14365d;color:#fff;padding:14px 28px}header b{font-size:18px}header span{color:#cfe0f5;margin-left:14px;font-size:13px}
main{padding:20px 28px;max-width:1350px}.tiles{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:16px}
.tile{background:#fff;border:1px solid #e1e5ea;border-radius:8px;padding:10px 16px;min-width:140px}
.tile .v{font-size:22px;font-weight:600}.tile .l{font-size:12px;color:#5b6576}
.bar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
select,input,button{font:inherit;font-size:13px;padding:6px 8px;border:1px solid #b6c2d0;border-radius:6px;background:#fff}
button{background:#14365d;color:#fff;border-color:#14365d;cursor:pointer}
table{border-collapse:collapse;width:100%;background:#fff;font-size:13px}th,td{padding:6px 8px;border-bottom:1px solid #eceff3;text-align:left;vertical-align:top}
th{background:#eef1f5}tr.r:hover{background:#f3f7fc;cursor:pointer}
.pill{padding:2px 8px;border-radius:10px;font-size:11px;font-weight:600;white-space:nowrap}
.READY{background:#dff3e4;color:#1d6b35}.AUTO-FIX{background:#fff2cc;color:#7a5a00}.HOLD{background:#fde2cf;color:#8a3d00}.REVIEW{background:#e3eefc;color:#1f4f8a}
.STOP,.ESCALATE{background:#f9d6d6;color:#8a1c1c}.flag{background:#e7ecf3;color:#14365d}
#detail{position:fixed;top:0;right:0;width:520px;max-width:100%;height:100%;overflow:auto;background:#fff;box-shadow:-4px 0 18px rgba(0,0,0,.15);padding:20px;display:none}
.muted{color:#6b7484;font-size:12px}h3{margin:16px 0 6px}
</style></head><body>
<header><b>Claim Check</b><span>offline review page · read-only · decisions are recorded in the web app</span></header>
<main><div class=tiles id=tiles></div>
<div class=bar>
 <input id=q placeholder="search claim / patient / agency / auth" size=34>
 <select id=tier><option value="">all routes</option></select>
 <select id=payer><option value="">all payers</option></select>
 <select id=flag><option value="">any uncertainty</option></select>
 <span id=count class=muted></span>
 <button id=dl>Download all predictions (CSV)</button>
</div>
<table><thead><tr><th>Claim</th><th>Payer</th><th>Service</th><th>DOS</th><th>Submit</th><th>Units</th><th>$</th><th>Prediction</th><th>Route</th><th>Flags</th></tr></thead><tbody id=tb></tbody></table>
</main><div id=detail></div>
<script id=data type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent), R = D.rows, S = D.summary;
const $ = id => document.getElementById(id);
function el(tag, attrs, ...kids){const e=document.createElement(tag);for(const k in attrs||{}){if(k==='class')e.className=attrs[k];else e.setAttribute(k,attrs[k]);}
  for(const k of kids){e.append(k instanceof Node?k:document.createTextNode(k==null?'':String(k)));}return e;}
const pct = x => (x*100).toFixed(1)+'%';
[[pct(S.exact),'exact status + code, retrospective out-of-time ('+S.n+' later claims)'],[pct(S.precision),'precision when flagging a denial'],
 [S.false_clear,'false clearances (payer D99s)'],[R.length,'claims to check'],[S.tiers.READY||0,'ready to submit'],
 ['$'+Math.round(S.at_risk).toLocaleString(),'billed value predicted to deny']]
 .forEach(([v,l])=>$('tiles').append(el('div',{class:'tile'},el('div',{class:'v'},v),el('div',{class:'l'},l))));
['STOP','ESCALATE','HOLD','AUTO-FIX','REVIEW','READY'].forEach(t=>$('tier').append(el('option',{value:t},t+' ('+(S.tiers[t]||0)+')')));
[...new Set(R.map(r=>r.payer))].sort().forEach(p=>$('payer').append(el('option',{value:p},p)));
Object.entries(S.flags).forEach(([f,n])=>$('flag').append(el('option',{value:f},f+' ('+n+')')));
function render(){
  const q=$('q').value.trim().toUpperCase(), t=$('tier').value, p=$('payer').value, f=$('flag').value;
  const rows=R.filter(r=>(!t||r.tier===t)&&(!p||r.payer===p)&&(!f||r.flags.some(x=>x.flag===f))&&
    (!q||[r.id,r.patient,r.agency,r.auth].join(' ').toUpperCase().includes(q)));
  $('count').textContent=rows.length+' of '+R.length+' claims';
  const tb=$('tb'); tb.replaceChildren();
  rows.forEach(r=>{const tr=el('tr',{class:'r'},el('td',{},r.id),el('td',{},r.payer),el('td',{},r.service),el('td',{},r.dos),
    el('td',{},r.submitted),el('td',{},r.units),el('td',{},r.amount.toFixed(2)),el('td',{},r.code||'paid'),
    el('td',{},el('span',{class:'pill '+r.tier},r.route)),el('td',{class:'muted'},r.flags.map(x=>x.flag).join(', ')));
    tr.onclick=()=>show(r); tb.append(tr);});
}
function show(r){
  const d=$('detail'); d.replaceChildren(); d.style.display='block';
  d.append(el('button',{},'Close'), el('h2',{},r.id+' '), el('span',{class:'pill '+r.tier},r.route),
    el('p',{},`${r.agency} · ${r.payer} · patient ${r.patient} · ${r.service} ${r.modifier} · DOS ${r.dos} (${r.dow}) · submit ${r.submitted} · ${r.units} units · $${r.amount.toFixed(2)} · auth ${r.auth||'—'} · freq ${r.freq}`),
    el('p',{},el('b',{},'Predicted: '), r.code?'DENIED – '+r.code:'PAID'));
  d.firstChild.onclick=()=>d.style.display='none';
  d.append(el('h3',{},'Rule checks'));
  if(!r.checks.length) d.append(el('p',{},'All payer rules pass.'));
  r.checks.forEach(c=>d.append(el('p',{},el('b',{},c.code+(c.reported?' (reported)':'')+': '),c.text,el('br'),el('span',{class:'muted'},'Source: '+c.source))));
  if(r.flags.length){d.append(el('h3',{},'Uncertainty flags (do not change the prediction)'));
    r.flags.forEach(f=>d.append(el('p',{},el('span',{class:'pill flag'},f.flag),' ',f.text)));}
}
$('dl').onclick=()=>{const lines=['claim_id,status,denial_code',...[...R].sort((a,b)=>a.id<b.id?-1:1).map(r=>[r.id,r.status,r.code].join(','))];
  const a=el('a',{href:URL.createObjectURL(new Blob([lines.join('\n')+'\n'],{type:'text/csv'})),download:'predictions.csv'});document.body.append(a);a.click();a.remove();};
['q','tier','payer','flag'].forEach(id=>$(id).addEventListener('input',render)); render();
</script></body></html>"""

if __name__ == "__main__":
    print("wrote", build())
