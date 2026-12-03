"""Demo UI: pre-submission claim checker for an agency billing team.

  /            dashboard: back-test accuracy, queue summary, filterable review queue
  /claim/<id>  every rule hit with its fix and source, flags, approve / override (logged)
  /ruleset     the rule set the engine currently applies (read-only, read from engine.py)
  /rules       AI-proposed rules awaiting human approval

Run:  python app.py   then open http://127.0.0.1:8050  (PORT=... to change; 5000 clashes with macOS AirPlay)
"""
import csv
import json
import re
from collections import Counter
from datetime import date, datetime

from flask import Flask, abort, redirect, render_template_string, request, url_for

import engine
import evaluate
from engine import DATA, FLAG_TEXT, OUT, RULE_SOURCES, load_claims, simulate
from predict import SEVERITY, route_for

DECISIONS = OUT / "decisions.csv"
RULE_DECISIONS = OUT / "rule_decisions.csv"

app = Flask(__name__)

CLAIM_DECISIONS = {"approve-fix", "override-submit", "override-hold"}
RULE_DECISION_VALUES = {"approve", "reject"}

# ---- compute once at start-up (deterministic, < 1s)
HIST = load_claims(DATA / "claims_history.csv")
PENDING = load_claims(DATA / "claims_to_check.csv")
RES = simulate(HIST, PENDING)
BY_ID = {c["claim_id"]: c for c in PENDING}
METRICS = evaluate.metrics(evaluate.run_out_of_time())   # headline: out-of-time, outcomes hidden

def route_group(v, flags=()):
    return route_for(v, flags).split(" ")[0]

def load_decisions(path):
    if not path.exists():
        return {}
    return {r["id"]: r for r in csv.DictReader(open(path))}

def log_decision(path, row):
    new = not path.exists()
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "decision", "comment", "timestamp"])
        if new:
            w.writeheader()
        w.writerow({**row, "timestamp": datetime.now().isoformat(timespec="seconds")})

# ---- presentation ------------------------------------------------------------------
# Route tiers are STATES, so they use the status palette (good / warning / serious /
# critical) and always carry an icon + label: colour never carries meaning alone.
TIERS = {
    "STOP":     {"label": "Stop",     "icon": "✕", "color": "#d03b3b", "ink": "#ffffff", "hint": "Duplicate: do not submit"},
    "ESCALATE": {"label": "Escalate", "icon": "▲", "color": "#9e2a2a", "ink": "#ffffff", "hint": "Past filing limit: supervisor decides"},
    "HOLD":     {"label": "Hold",     "icon": "❚❚", "color": "#ec835a", "ink": "#ffffff", "hint": "EVV, authorization or contract to resolve"},
    "AUTO-FIX": {"label": "Auto-fix", "icon": "✎", "color": "#fab219", "ink": "#0b0b0b", "hint": "Fix pre-filled: biller approves"},
    "REVIEW":   {"label": "Review",   "icon": "↻", "color": "#3b82c4", "ink": "#ffffff", "hint": "Predicted paid, could flip"},
    "READY":    {"label": "Ready",    "icon": "✓", "color": "#0ca30c", "ink": "#ffffff", "hint": "Clean: submit"},
}
PAYER_SHORT = {"PY01": "Northwind", "PY02": "Harbor", "PY03": "Summit"}
DECISION_LABEL = {"approve-fix": "Approved", "override-submit": "Overridden: submit", "override-hold": "Overridden: hold",
                  "approve": "Approved", "reject": "Rejected"}
REC_LABEL = {"encode_rule": "Recommended", "investigate": "Needs investigation", "not_a_rule": "No rule found"}


def compact_money(x):
    return f"${x / 1000:,.1f}K" if x >= 10_000 else f"${x:,.0f}"


MACROS = r"""
{% macro tier_pill(t, text=None) -%}
<span class="pill tier" style="--c:{{ tiers[t].color }}" title="{{ text or tiers[t].hint }}"><span class=ic>{{ tiers[t].icon }}</span>{{ tiers[t].label }}</span>
{%- endmacro %}
{% macro flag_chip(f, pretty=False) -%}<span class="chip" title="{{ f }}">{{ f.replace('_',' ').lower().capitalize() if pretty else f }}</span>{%- endmacro %}
{% macro decision_badge(d) -%}
{% if d %}<span class="pill dec {{ 'neg' if 'override' in d or d == 'reject' else 'pos' }}" data-raw="{{ d }}">{{ dlabel.get(d, d) }}</span>{% endif %}
{%- endmacro %}
"""

BASE = """<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>{{ title }} · Claim Check</title>
<style>
:root{--ink:#16202e;--ink2:#4a5568;--muted:#6b7280;--line:#e6e8ec;--bg:#f4f5f7;--card:#fff;
 --brand:#14365d;--brand2:#1f4f86;--accent:#2563c9;--radius:12px;--shadow:0 1px 2px rgba(16,24,40,.05),0 1px 3px rgba(16,24,40,.06)}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,sans-serif;-webkit-font-smoothing:antialiased}
a{color:var(--accent);text-decoration:none} a:hover{text-decoration:underline}
code,.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px}
/* top bar */
.top{background:linear-gradient(90deg,var(--brand),var(--brand2));color:#fff}
.top .in{max-width:1320px;margin:0 auto;padding:0 28px;height:60px;display:flex;align-items:center;gap:32px}
.brand{display:flex;align-items:center;gap:10px;font-weight:650;font-size:16px;letter-spacing:.1px}
.logo{width:30px;height:30px;border-radius:8px;background:rgba(255,255,255,.16);display:grid;place-items:center;font-size:16px}
.brand small{display:block;font-weight:400;font-size:11.5px;color:#c9d8ec;margin-top:-3px}
.nav{display:flex;gap:4px;height:100%}
.nav a{color:#d6e2f3;display:flex;align-items:center;padding:0 14px;border-bottom:3px solid transparent;font-weight:500}
.nav a:hover{color:#fff;text-decoration:none;background:rgba(255,255,255,.06)}
.nav a.on{color:#fff;border-bottom-color:#fff}
.top .meta{margin-left:auto;font-size:12px;color:#c9d8ec;display:flex;align-items:center;gap:18px}
.user{display:flex;align-items:center;gap:8px;color:#fff;font-weight:500}.av{width:28px;height:28px;border-radius:50%;background:rgba(255,255,255,.18);display:grid;place-items:center;font-size:11px;font-weight:700;letter-spacing:.3px}
main{max-width:1320px;margin:0 auto;padding:26px 28px 60px}
h1{font-size:22px;margin:0;font-weight:650;letter-spacing:-.2px} h2{font-size:17px;margin:0 0 4px;font-weight:650}
h3{font-size:12px;margin:0 0 10px;font-weight:650;color:var(--ink2);text-transform:uppercase;letter-spacing:.6px}
.sub{color:var(--muted);margin:4px 0 0}
.pagehead{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;margin-bottom:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);box-shadow:var(--shadow);padding:20px 22px}
.stack>*+*{margin-top:16px}
/* KPI */
.kpis{display:grid;grid-template-columns:1.5fr repeat(5,1fr);gap:14px;margin-bottom:18px}
.kpi{padding:16px 18px}.kpi .l{font-size:12.5px;color:var(--ink2)}.kpi .v{font-size:26px;font-weight:650;letter-spacing:-.4px;margin-top:2px}
.kpi .d{font-size:12px;color:var(--muted);margin-top:2px}
.kpi.hero{background:linear-gradient(135deg,#ffffff,#f3f7fd)}.kpi.hero .v{font-size:48px;line-height:1.05;color:var(--brand)}
/* segmented bar */
.seg{display:flex;gap:2px;height:28px;margin:6px 0 10px}
.seg a{display:flex;align-items:center;padding-left:8px;border-radius:4px;color:var(--ink-on);font-size:12px;font-weight:600;min-width:6px;text-decoration:none}
.seg a:hover{filter:brightness(1.07);text-decoration:none}.seg a.dim{opacity:.35}
.legend{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:12.5px;color:var(--ink2)}
.legend a{color:var(--ink2);display:flex;align-items:center;gap:6px}.legend .sw{width:10px;height:10px;border-radius:3px}
.legend b{color:var(--ink);font-weight:600}
/* pills & chips */
.pill{display:inline-flex;align-items:center;gap:6px;padding:2px 10px 2px 8px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap;line-height:20px}
.pill.tier{background:color-mix(in srgb,var(--c) 14%,#fff);color:var(--ink);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--c) 35%,#fff)}
.pill.tier .ic{color:var(--c);font-size:11px;width:12px;text-align:center}
.pill.code{background:#fdecec;color:#8a1c1c;padding:2px 9px;font-family:ui-monospace,Menlo,monospace}
.pill.paid{background:#e9f7ea;color:#1d6b35}
.pill.dec.pos{background:#e9f7ea;color:#1d6b35}.pill.dec.neg{background:#fff4e5;color:#8a4b00}
.chip{display:inline-block;background:#eef2f7;color:#334155;border-radius:6px;padding:1px 7px;font-size:11px;font-weight:600;letter-spacing:.2px;margin:1px 2px 1px 0;white-space:nowrap}
/* filters */
.filters{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:16px 0 12px}
.filters .lbl{font-size:12px;color:var(--muted);font-weight:600;margin-right:2px;text-transform:uppercase;letter-spacing:.5px}
.fchip{display:inline-flex;align-items:center;gap:6px;padding:5px 11px;border-radius:999px;background:#fff;border:1px solid var(--line);color:var(--ink);font-size:12.5px;font-weight:500}
.fchip:hover{border-color:#c5cbd5;text-decoration:none}.fchip.on{background:var(--brand);border-color:var(--brand);color:#fff}
.fchip .n{color:var(--muted);font-variant-numeric:tabular-nums}.fchip.on .n{color:#c9d8ec}
.search{margin-left:auto;position:relative}.search input{width:300px;padding:8px 12px 8px 32px;border:1px solid var(--line);border-radius:10px;font:inherit;background:#fff}
.search input:focus{outline:2px solid #bcd3f5;border-color:#7aa6e0}.search svg{position:absolute;left:11px;top:11px;color:var(--muted)}
/* table */
.tablecard{padding:0;overflow:hidden}
.tbar{display:flex;justify-content:space-between;align-items:center;padding:12px 18px;border-bottom:1px solid var(--line);font-size:12.5px;color:var(--ink2)}
table{border-collapse:collapse;width:100%}
th{position:sticky;top:0;background:#f8f9fb;color:var(--ink2);font-size:11.5px;text-transform:uppercase;letter-spacing:.5px;font-weight:600;text-align:left;padding:10px 14px;border-bottom:1px solid var(--line)}
td{padding:10px 14px;border-bottom:1px solid #f0f2f5;vertical-align:middle}
tbody tr{cursor:pointer}tbody tr:hover{background:#f7faff}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
td.nw,th{white-space:nowrap}
td.id a{font-family:ui-monospace,Menlo,monospace;font-weight:600}
.small{font-size:12px;color:var(--muted)}
.empty{padding:40px;text-align:center;color:var(--muted)}
/* claim page */
.crumb{font-size:13px;margin-bottom:12px;display:inline-block}
.claimhead{display:flex;justify-content:space-between;gap:20px;align-items:flex-start}
.claimhead .cid{font-family:ui-monospace,Menlo,monospace;font-size:24px;font-weight:700;letter-spacing:-.3px}
.outcome{text-align:right}.outcome .big{font-size:20px;font-weight:700}.outcome .big.den{color:#b42318}.outcome .big.ok{color:#1d6b35}
.facts{display:grid;grid-template-columns:repeat(5,1fr);gap:14px 20px;margin-top:18px;padding-top:16px;border-top:1px solid var(--line)}
.facts dt{font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px}.facts dd{margin:2px 0 0;font-weight:550}
.grid2{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(0,1fr);gap:16px;margin-top:16px;align-items:start}
.action{border-left:4px solid var(--c);background:color-mix(in srgb,var(--c) 7%,#fff)}
.action .what{font-size:15px;font-weight:600;margin-top:6px}
.rule{display:grid;grid-template-columns:auto 1fr;gap:4px 14px;padding:14px 0;border-top:1px solid #f0f2f5}
.rule:first-of-type{border-top:0;padding-top:4px}
.rule .rc{font-family:ui-monospace,Menlo,monospace;font-weight:700;background:#f1f3f7;border-radius:8px;padding:4px 9px;height:fit-content}
.rule.rep .rc{background:#fdecec;color:#8a1c1c}
.rule .tag{font-size:11px;font-weight:700;color:#b42318;text-transform:uppercase;letter-spacing:.5px;margin-left:6px}
.rule .src{font-size:12px;color:var(--muted);margin-top:6px;padding-left:10px;border-left:2px solid var(--line)}
.note{font-size:12.5px;color:var(--ink2);background:#f8f9fb;border-radius:8px;padding:10px 12px;margin-top:12px}
.flag{padding:10px 0;border-top:1px solid #f0f2f5}.flag:first-of-type{border-top:0;padding-top:0}.flag p{margin:6px 0 0;color:var(--ink2);font-size:13px}
textarea{width:100%;min-height:72px;padding:10px 12px;border:1px solid var(--line);border-radius:10px;font:inherit;resize:vertical}
textarea:focus{outline:2px solid #bcd3f5;border-color:#7aa6e0}
.btns{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
button{font:inherit;font-weight:600;font-size:13px;padding:8px 14px;border-radius:9px;border:1px solid var(--brand);background:var(--brand);color:#fff;cursor:pointer}
button:hover{background:var(--brand2)}button.alt{background:#fff;color:var(--ink);border-color:#cfd5de}button.alt:hover{background:#f5f7fa}
button.danger{background:#fff;color:#b42318;border-color:#f1b5b0}button.danger:hover{background:#fff5f4}
.banner{border-radius:10px;padding:10px 12px;font-size:13px;margin-bottom:12px}
.banner.ok{background:#e9f7ea;color:#14532d}.banner.err{background:#fdecec;color:#8a1c1c}
/* rules page */
.prop .head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}
.prop .head .t{font-weight:650;font-size:15px}
.rec{font-size:11.5px;font-weight:700;padding:3px 10px;border-radius:999px;text-transform:uppercase;letter-spacing:.4px}
.rec.encode_rule{background:#e9f7ea;color:#1d6b35}.rec.investigate{background:#fff4e5;color:#8a4b00}.rec.not_a_rule{background:#eef2f7;color:#475569}
.conf{font-size:12px;color:var(--muted);margin-left:8px}
.kv{display:grid;grid-template-columns:150px 1fr;gap:10px 16px;margin-top:14px;font-size:13.5px}
.kv dt{color:var(--muted);font-weight:600}.kv dd{margin:0}
.checkbox{background:#0f1b2d;color:#d7e3f4;border-radius:8px;padding:8px 12px;display:block;white-space:pre-wrap}
.callout{background:linear-gradient(135deg,#f1f6fd,#fff);border:1px solid #dbe6f5}
.callout .kicker{display:inline-block;font-size:11px;font-weight:700;color:var(--brand);background:#e3ecf8;border-radius:999px;padding:2px 9px;margin-bottom:8px;letter-spacing:.3px}
@media (max-width:1100px){.kpis{grid-template-columns:repeat(3,1fr)}.grid2{grid-template-columns:1fr}.facts{grid-template-columns:repeat(3,1fr)}.search{margin-left:0}}
</style></head><body>
<div class=top><div class=in>
 <div class=brand><div class=logo>✓</div><div>Claim Check<small>Pre-submission review · Exchange4Health</small></div></div>
 <nav class=nav><a href="/" class="{{ 'on' if active == 'queue' }}">Review queue</a><a href="/ruleset" class="{{ 'on' if active == 'ruleset' }}">Rule set</a><a href="/rules" class="{{ 'on' if active == 'rules' }}">Rule suggestions</a></nav>
 <div class=meta><span>{{ nclaims }} claims · 3 payers</span><span class=user><span class=av>BT</span>Billing team</span></div>
</div></div>
<main>{{ body|safe }}</main></body></html>"""


def page(body, title="Claim Check", active="queue", **ctx):
    ctx.update(tiers=TIERS, dlabel=DECISION_LABEL, payer_short=PAYER_SHORT)
    return render_template_string(BASE, body=render_template_string(MACROS + body, **ctx),
                                  title=title, active=active, nclaims=len(PENDING))


@app.route("/")
def index():
    flt = request.args.get("route")
    flag_flt = request.args.get("flag")
    q = request.args.get("q", "").strip().upper()
    dec = load_decisions(DECISIONS)
    rows = []
    for c in PENDING:
        code, v, flags = RES[c["claim_id"]]
        g = route_group(v, flags)
        if flt and g != flt:
            continue
        if flag_flt and flag_flt not in flags:
            continue
        if q and q not in " ".join([c["claim_id"], c["patient_id"], c["agency_id"], c["auth_id"]]).upper():
            continue
        rows.append({"c": c, "code": code, "g": g, "route": route_for(v, flags), "hits": [k for k in v if k != code],
                     "flags": flags, "dec": dec.get(c["claim_id"], {}).get("decision", "")})
    rows.sort(key=lambda r: (SEVERITY.index(r["g"]), -float(r["c"]["billed_amount"])))
    groups = Counter(route_group(*RES[c["claim_id"]][1:]) for c in PENDING)
    at_risk = sum(float(c["billed_amount"]) for c in PENDING if RES[c["claim_id"]][0])
    flag_counts = Counter(f for c in PENDING for f in RES[c["claim_id"]][2])
    total = len(PENDING)
    seg = [{"t": t, "n": groups[t], "share": groups[t] / total} for t in SEVERITY if groups[t]]
    return page("""
<div class=pagehead><div><h1>Review queue</h1>
<p class=sub>Every claim checked against every payer rule before submission. Worst first, then by value.</p></div></div>

<div class=kpis>
 <div class="card kpi hero"><div class=l>Exact status + code accuracy</div><div class=v>{{ '%.1f'|format(m.exact*100) }}%</div>
  <div class=d>Validated on {{ '{:,}'.format(m.n) }} later claims with outcomes hidden (out-of-time test)</div></div>
 <div class="card kpi"><div class=l>Precision on denials</div><div class=v>{{ '%.1f'|format(m.precision*100) }}%</div><div class=d>{{ m.false_alarm }} false alarm</div></div>
 <div class="card kpi"><div class=l>False clearances</div><div class=v>{{ m.false_clear }}</div><div class=d>all payer manual-review D99s</div></div>
 <div class="card kpi"><div class=l>Claims to check</div><div class=v>{{ total }}</div><div class=d>pending submission</div></div>
 <div class="card kpi"><div class=l>Ready to submit</div><div class=v>{{ groups['READY'] }}</div><div class=d>{{ '%.0f'|format(groups['READY']/total*100) }}% of the batch</div></div>
 <div class="card kpi"><div class=l>Billed value at risk</div><div class=v>{{ money(at_risk) }}</div><div class=d>predicted to be denied</div></div>
</div>

<div class=card>
 <h3>Work queue by route</h3>
 <div class=seg role=img aria-label="Work queue: {% for s in seg %}{{ tiers[s.t].label }} {{ s.n }}{{ ', ' if not loop.last }}{% endfor %}">
 {% for s in seg %}<a href="/?route={{ s.t }}" class="{{ 'dim' if flt and flt != s.t }}" style="flex:{{ s.n }};background:{{ tiers[s.t].color }};--ink-on:{{ tiers[s.t].ink }};color:{{ tiers[s.t].ink }}"
   title="{{ tiers[s.t].label }}: {{ s.n }} claims ({{ '%.1f'|format(s.share*100) }}%) · {{ tiers[s.t].hint }}">{% if s.share >= 0.06 %}{{ s.n }}{% endif %}</a>{% endfor %}
 </div>
 <div class=legend>{% for s in seg %}<a href="/?route={{ s.t }}"><span class=sw style="background:{{ tiers[s.t].color }}"></span><span>{{ tiers[s.t].icon }} {{ tiers[s.t].label }}</span>{% if s.share < 0.06 %}<b>{{ s.n }}</b>{% endif %}<span class=small>· {{ tiers[s.t].hint }}</span></a>{% endfor %}</div>
</div>

<div class=filters>
 <span class=lbl>Route</span>
 <a class="fchip {{ 'on' if not flt and not flag_flt and not q }}" href="/">All <span class=n>{{ total }}</span></a>
 {% for g in ['STOP','ESCALATE','HOLD','AUTO-FIX','REVIEW','READY'] %}<a class="fchip {{ 'on' if flt == g }}" href="/?route={{g}}">{{ tiers[g].icon }} {{ tiers[g].label }} <span class=n>{{ groups[g] }}</span></a>{% endfor %}
 <form class=search><svg width=14 height=14 viewBox="0 0 24 24" fill=none stroke=currentColor stroke-width=2.5 stroke-linecap=round aria-hidden=true><circle cx=11 cy=11 r=7></circle><path d="M20 20l-3.5-3.5"></path></svg><input name=q placeholder="Search claim, patient, agency or auth" value="{{ q }}"></form>
</div>
<div class=filters style="margin-top:0">
 <span class=lbl>Uncertainty</span>
 {% for f, n in flag_counts.items() %}<a class="fchip {{ 'on' if flag_flt == f }}" href="/?flag={{f}}">{{ f.replace('_',' ').lower().capitalize() }} <span class=n>{{ n }}</span></a>{% endfor %}
</div>

<div class="card tablecard">
 <div class=tbar><span>Showing <b>{{ rows|length }}</b> of {{ total }} claims{% if flt %} · route {{ tiers[flt].label }}{% endif %}{% if flag_flt %} · {{ flag_flt }}{% endif %}{% if q %} · “{{ q }}”{% endif %}</span>
 {% if flt or flag_flt or q %}<a href="/">Clear filters</a>{% endif %}</div>
 {% if rows %}
 <table><thead><tr><th>Claim</th><th>Payer</th><th>Service</th><th>Date of service</th><th>Submit</th><th class=num>Units</th><th class=num>Billed</th><th>Prediction</th><th>Route</th><th>Flags</th><th>Decision</th></tr></thead><tbody>
 {% for r in rows %}<tr onclick="location.href='/claim/{{ r.c.claim_id }}'">
 <td class=id><a href="/claim/{{ r.c.claim_id }}">{{ r.c.claim_id }}</a></td><td>{{ payer_short[r.c.payer] }}</td><td class=mono>{{ r.c.service_code }}</td>
 <td class=nw>{{ r.c.dos }}</td><td class=nw>{{ r.c.submitted }}</td><td class=num>{{ r.c.units }}</td><td class=num>${{ '%.2f'|format(r.c.billed_amount|float) }}</td>
 <td class=nw>{% if r.code %}<span class="pill code">{{ r.code }}</span>{% if r.hits %} <span class=small>+{{ r.hits|join(', ') }}</span>{% endif %}{% else %}<span class="pill paid">Paid</span>{% endif %}</td>
 <td>{{ tier_pill(r.g, r.route) }}</td><td>{% for f in r.flags %}{{ flag_chip(f, True) }}{% endfor %}</td><td>{{ decision_badge(r.dec) }}</td></tr>{% endfor %}
 </tbody></table>
 {% else %}<div class=empty>No claims match these filters.</div>{% endif %}
</div>
""", m=METRICS, rows=rows, groups=groups, total=total, at_risk=at_risk, flag_counts=flag_counts, seg=seg,
       q=request.args.get("q", ""), flt=flt, flag_flt=flag_flt, money=compact_money, title="Review queue")


@app.route("/claim/<cid>", methods=["GET", "POST"])
def claim(cid):
    if cid not in BY_ID:
        abort(404)
    if request.method == "POST":
        if request.form.get("decision") not in CLAIM_DECISIONS:
            abort(400)
        if request.form["decision"].startswith("override") and not request.form.get("comment", "").strip():
            return redirect(url_for("claim", cid=cid, err=1))
        log_decision(DECISIONS, {"id": cid, "decision": request.form["decision"], "comment": request.form.get("comment", "")})
        return redirect(url_for("claim", cid=cid))
    c = BY_ID[cid]
    code, v, flags = RES[cid]
    dec = load_decisions(DECISIONS).get(cid)
    g = route_group(v, flags)
    return page("""
<a class=crumb href="/">← Review queue</a>
<div class=card>
 <div class=claimhead>
  <div><div class=cid>{{ c.claim_id }}</div><div style="margin-top:8px">{{ tier_pill(g, route) }}</div></div>
  <div class=outcome><div class=small>Predicted outcome</div>
   {% if code %}<div class="big den">Denied · {{ code }}</div>{% else %}<div class="big ok">Paid</div>{% endif %}</div>
 </div>
 <dl class=facts>
  <div><dt>Payer</dt><dd>{{ payer_short[c.payer] }} <span class=small>({{ c.payer }})</span></dd></div>
  <div><dt>Agency</dt><dd>{{ c.agency_id }}</dd></div>
  <div><dt>Patient</dt><dd>{{ c.patient_id }}</dd></div>
  <div><dt>Service</dt><dd class=mono>{{ c.service_code }} {{ c.modifier or '' }}</dd></div>
  <div><dt>Date of service</dt><dd>{{ c.dos }} <span class=small>{{ c.dos.strftime('%a') }}</span></dd></div>
  <div><dt>Submit date</dt><dd>{{ c.submitted }}</dd></div>
  <div><dt>Units</dt><dd>{{ c.units }}</dd></div>
  <div><dt>Billed</dt><dd>${{ '%.2f'|format(c.billed_amount|float) }}</dd></div>
  <div><dt>Authorization</dt><dd class=mono>{{ c.auth_id or '—' }}</dd></div>
  <div><dt>Frequency</dt><dd>{{ c.frequency_code }}{% if c.frequency_code == '7' %} <span class=small>correction of {{ c.original_claim_id }}</span>{% endif %}</dd></div>
 </dl>
</div>

<div class=grid2>
 <div class=card>
  <h3>Rule checks</h3>
  <p class=small style="margin:-6px 0 10px">Every payer rule is evaluated; the payer reports only the first in its precedence order.</p>
  {% if not v %}<div class="banner ok">✓ All payer rules pass.</div>{% endif %}
  {% for k, txt in v.items() %}<div class="rule {{ 'rep' if k == code }}"><div class=rc>{{ k }}</div>
   <div><div>{% if k == code %}<span class=tag style="margin:0 0 4px;display:block">Reported to payer</span>{% endif %}{{ txt }}</div>
   <div class=src>Source: {{ sources[k] }}</div></div></div>{% endfor %}
  {% if v|length > 1 %}<div class=note>Fix every rule above, not just the reported one: otherwise the corrected claim is denied for the next rule.</div>{% endif %}
 </div>

 <div class=stack>
  <div class="card action" style="--c:{{ tiers[g].color }}">
   <h3 style="margin-bottom:0">What to do</h3>
   <div class=what>{{ tiers[g].icon }} {{ action[0]|upper }}{{ action[1:] }}</div>
   <div class=small style="margin-top:6px">Based on the payer rules above. Every action needs approval; nothing is submitted automatically.</div>
  </div>



  <div class=card>
   <h3>Decision</h3>
   {% if dec %}<div class="banner ok">Recorded: <b>{{ dlabel.get(dec.decision, dec.decision) }}</b>{% if dec.comment %} · “{{ dec.comment }}”{% endif %}<br><span class=small>{{ dec.timestamp.replace('T', ' at ') }} · saved to the audit log</span></div>{% endif %}
   {% if err %}<div class="banner err">An override needs a comment explaining why.</div>{% endif %}
   <form method=post>
    <textarea name=comment placeholder="Comment (required for an override)"></textarea>
    <div class=btns>
     <button name=decision value="approve-fix">Approve suggested action</button>
     <button class=alt name=decision value="override-hold">Override: hold</button>
     <button class=danger name=decision value="override-submit">Override: submit as is</button>
    </div>
   </form>
  </div>

  {% if flags %}<div class=card><h3>Uncertainty flags</h3><p class=small style="margin:-6px 0 8px">Shown beside the prediction; they never change it.</p>
   {% for f in flags %}<div class=flag>{{ flag_chip(f) }}<p>{{ flag_text[f] }}</p></div>{% endfor %}</div>{% endif %}
 </div>
</div>
""", c=c, code=code, v=v, g=g, route=route_for(v, flags), action=route_for(v, flags).split(" - ", 1)[-1], err=request.args.get("err"), dec=dec,
       flags=flags, flag_text=FLAG_TEXT, sources=RULE_SOURCES, title=cid)


def denial_meanings():
    rows = re.findall(r"^\|\s*(D\d\d)\s*\|\s*(.+?)\s*\|\s*$", (DATA / "denial_codes.md").read_text(), re.M)
    return dict(rows)


def payer_parameters():
    """Every payer-specific setting, computed by calling the engine so the page can't drift from it."""
    def filing(p):
        before, after = engine.timely_limit(p, date(2026, 7, 31)), engine.timely_limit(p, date(2026, 8, 1))
        if before is None:
            return "No limit (in-state HCBS; assumed for all Harbor claims)"
        return f"{before} days" if before == after else f"{before} days; {after} days for dates of service from 1 Aug 2026"

    def rounding(p):
        if engine.evv_units(p, 23) == 2:
            return f"8-minute rule: a final 8+ minutes counts as a unit (23 min = 2 units, 22 min = {engine.evv_units(p, 22)} unit)"
        return f"Complete 15-minute units only (29 min = {engine.evv_units(p, 29)} unit)"

    def modifier(p):
        wk, we = engine.required_modifier(p, "T1019", date(2026, 9, 2)), engine.required_modifier(p, "T1019", date(2026, 9, 5))
        if not wk:
            return "None required"
        return f"T1019 must carry {wk}; weekend T1019 from 1 Sep 2026 must carry {we}" if we != wk else f"T1019 must carry {wk}"

    rows = []
    for p, name in engine.PAYER_NAMES.items():
        extra = "None"
        if p == "PY03" and engine.LEARNED_RULES_ENABLED:
            extra = (f"Amendment 3 (provisional): units must be whole hours (a multiple of 4) "
                     f"for dates of service from {engine.PY03_AMENDMENT3_START:%-d %b %Y}")
        rows.append({"payer": p, "name": name, "filing": filing(p), "rounding": rounding(p), "modifier": modifier(p),
                     "daily": f"{engine.PY02_DAILY_MAX} paid units per member per day, all services" if p == "PY02" else "None",
                     "extra": extra, "precedence": engine.PRECEDENCE_BY_PAYER.get(p, engine.DEFAULT_PRECEDENCE)})
    return rows


@app.route("/ruleset")
def ruleset():
    reported = Counter(RES[c["claim_id"]][0] for c in PENDING if RES[c["claim_id"]][0])
    hits = Counter(k for c in PENDING for k in RES[c["claim_id"]][1])
    meaning = denial_meanings()
    rules = [{"code": k, "meaning": meaning.get(k, ""), "source": src, "provisional": src.startswith("PROVISIONAL"),
              "reported": reported[k], "hits": hits[k]} for k, src in sorted(RULE_SOURCES.items())]
    return page("""
<div class=pagehead><div><h1>Rule set</h1>
<p class=sub>The rules the engine applies to every claim right now, read directly from the code. This page is read-only: a rule only changes after it is written into the engine and passes the tests.</p></div></div>

<div class="card tablecard">
 <div class=tbar><span><b>Denial rules</b> · {{ rules|length }} checked automatically</span><span>Counts are for the {{ total }} pending claims</span></div>
 <table><thead><tr><th>Code</th><th>Rule</th><th>Source</th><th>Status</th><th class=num>Reported</th><th class=num>All hits</th></tr></thead><tbody>
 {% for r in rules %}<tr style="cursor:default"><td><span class="pill code">{{ r.code }}</span></td><td>{{ r.meaning }}</td><td class=small>{{ r.source }}</td>
  <td class=nw>{% if r.provisional %}<span class="pill dec neg">Provisional</span>{% else %}<span class="pill dec pos">Documented</span>{% endif %}</td>
  <td class=num title="Claims where this is the code the payer will report">{{ r.reported }}</td><td class=num>{{ r.hits }}</td></tr>{% endfor %}
 <tr style="cursor:default"><td><span class="pill code">D99</span></td><td>{{ d99 }}</td><td class=small>Payer manual review</td><td class=nw><span class=chip>Not predictable</span></td><td class=num>–</td><td class=num>–</td></tr>
 </tbody></table>
</div>

<div class="card tablecard" style="margin-top:16px">
 <div class=tbar><span><b>Payer settings</b></span><span>Computed by calling the engine</span></div>
 <table><thead><tr><th></th>{% for p in payers %}<th>{{ p.name }} ({{ p.payer }})</th>{% endfor %}</tr></thead><tbody>
 {% for label, key in [('Timely filing','filing'),('EVV rounding','rounding'),('Modifier','modifier'),('Daily maximum','daily'),('Contract rules','extra')] %}
 <tr style="cursor:default"><th style="position:static">{{ label }}</th>{% for p in payers %}<td>{{ p[key] }}</td>{% endfor %}</tr>{% endfor %}
 <tr style="cursor:default"><th style="position:static">Code reported first</th>{% for p in payers %}<td class=mono>{{ p.precedence|join(' > ') }}</td>{% endfor %}</tr>
 </tbody></table>
</div>

<div class="card note" style="margin-top:16px">
 <b>Applied to all payers:</b> only verified EVV time counts; a visit belongs to its clock-in date and same-day visits for the same patient and service are added together.
 Paid claims draw down authorization units (and Harbor's daily maximum) in submission order, with claim ID breaking same-day ties.
 A frequency-1 claim for the same payer, patient, service and date as an earlier claim is a duplicate; frequency-7 corrections are not.
 When a claim breaks several rules the payer reports one code, chosen by the per-payer order above (learned from claims submitted before {{ cutoff }}).
</div>
""", rules=rules, payers=payer_parameters(), total=len(PENDING), d99=meaning.get("D99", ""),
        cutoff=f"{engine.VALIDATION_CUTOFF:%-d %b %Y}", title="Rule set", active="ruleset")


@app.route("/rules", methods=["GET", "POST"])
def rules():
    if request.method == "POST":
        if request.form.get("decision") not in RULE_DECISION_VALUES or not request.form.get("id"):
            abort(400)
        log_decision(RULE_DECISIONS, {"id": request.form["id"], "decision": request.form["decision"], "comment": ""})
        return redirect(url_for("rules"))
    path = OUT / "rule_candidates.json"
    data = json.load(open(path)) if path.exists() else None
    dec = load_decisions(RULE_DECISIONS)
    return page("""
<div class=pagehead><div><h1>Rule suggestions</h1>
<p class=sub>Payer rules detected from denial patterns that the current rule set doesn't explain. A suggestion takes effect only after it is approved and validated against claims history.</p></div></div>
<div class="card callout">
 <span class=kicker>Denial pattern analysis{% if data and data.discovery_window %} · based on {{ data.discovery_window }}{% endif %}</span>
 {% if not data %}<p class=small style="margin:0">No suggestions yet.</p>{% else %}<p style="margin:0;color:var(--ink2)">{{ data.summary }}</p>{% endif %}
</div>
{% if data %}<div class=stack style="margin-top:16px">{% for c in data.candidates %}
{% set key = c.payer_id ~ '|' ~ c.denial_code ~ '|' ~ loop.index %}
<div class="card prop">
 <div class=head><div><div class=t>{{ c.payer_id }} · {{ c.denial_code }}</div></div>
  <div><span class="rec {{ c.recommendation }}">{{ rec_label[c.recommendation] }}</span><span class=conf>{{ c.confidence|capitalize }} confidence</span></div></div>
 <dl class=kv>
  <dt>Suggested rule</dt><dd>{{ c.rule_statement }}</dd>
  <dt>Machine check</dt><dd><code class=checkbox>{{ c.machine_check }}</code></dd>
  <dt>Effective from</dt><dd>{{ c.effective_from }}</dd>
  <dt>Evidence</dt><dd>{{ c.evidence }}</dd>
  <dt>Counter-evidence</dt><dd>{{ c.counter_evidence }}</dd>
 </dl>
 <div style="margin-top:14px;padding-top:14px;border-top:1px solid var(--line)">
 {% if dec.get(key) %}<span class="pill dec {{ 'pos' if dec[key].decision == 'approve' else 'neg' }}">Decision: {{ dlabel[dec[key].decision] }}</span> <span class=small>{{ dec[key].timestamp }}</span>
 {% else %}<form method=post class=btns style="margin:0"><input type=hidden name=id value="{{ key }}"><button name=decision value=approve>Approve rule</button>
 <button class=alt name=decision value=reject>Reject</button></form>{% endif %}
 </div>
</div>{% endfor %}</div>{% endif %}
""", data=data, dec=dec, rec_label=REC_LABEL, title="Rule suggestions", active="rules")


if __name__ == "__main__":
    import os
    app.run(debug=False, host="127.0.0.1", port=int(os.environ.get("PORT", 8050)))
