#!/usr/bin/env python3
"""Nissan Z ESM docs viewer — static files + human-navigable pages.

Bind: 127.0.0.1:8787 (public access only via Cloudflare Tunnel + Access).
Origin guard: requires the Cf-Access-Authenticated-User-Email or Cf-Access-Jwt-Assertion header.

Route map
  /                landing (what this is, where things are, key pages)
  /browse/<year>   manual tree by section (LEVEL1 > LEVEL2 > LEVEL3 > page title)
  /wiring[/<yr>]   every per-system wiring-diagram PDF (WD_pdf), grouped by section
  /can             CAN bus topology explainer + links to the CAN pages per manual year
  /tsbs            the 84 Z TSBs / TechTalk PDFs
  /search?q=       full-text search across the manual TEXT.txt dumps
  /<year>Z/...     raw ESM pages + illustrations + PDFs (served as files)
"""
import csv
import html
import json
import os
import re
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = "/home/user/projects/nissan-z-openpilot/docs/esm"
META = "/home/user/projects/nissan-z-openpilot/web/meta"
BIND = ("127.0.0.1", 8787)

_index_cache = {}
_search_cache = {}
_wd_cache = {}

CSS = """
*{box-sizing:border-box}
body{font:15px/1.5 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;max-width:1150px;margin:0 auto;padding:0 18px 60px;color:#111;background:#fff}
a{color:#0b57d0;text-decoration:none} a:hover{text-decoration:underline}
nav.top{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;padding:12px 0;border-bottom:1px solid #e3e3e3;margin-bottom:18px;font-size:14px}
nav.top b{font-size:15px}
nav.top a.cur{font-weight:600;color:#111}
h1{font-size:24px;margin:6px 0 2px} h2{font-size:18px;margin:26px 0 8px} h3{font-size:15px;margin:16px 0 4px}
.muted{color:#666;font-size:13px} .card{border:1px solid #ddd;border-radius:10px;padding:10px 14px;margin:8px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:10px}
.grid a.tile{display:block;border:1px solid #d5dbe3;border-radius:10px;padding:12px 14px;background:#fafcff}
.grid a.tile b{font-size:15px} .grid a.tile div{font-size:13px;color:#555;margin-top:3px}
form.search{display:flex;gap:8px;margin:14px 0 6px}
input[type=search],input[type=text]{flex:1;padding:9px 12px;font-size:15px;border:1px solid #bbb;border-radius:8px}
button{padding:9px 16px;border:1px solid #0b57d0;background:#0b57d0;color:#fff;border-radius:8px;font-size:15px}
table{border-collapse:collapse;width:100%} td,th{padding:4px 10px 4px 0;text-align:left;vertical-align:top;border-bottom:1px solid #eee;font-size:14px}
code{background:#f3f4f6;padding:1px 5px;border-radius:4px;font-size:13px}
details{margin:2px 0} summary{cursor:pointer;padding:3px 0;font-weight:600}
summary .cnt{font-weight:400;color:#777;font-size:13px}
details details summary{font-weight:500;font-size:14px}
ul.pages{list-style:none;margin:2px 0 10px;padding-left:20px}
ul.pages li{padding:1px 0;font-size:14px}
ul.pages .id{color:#999;font-size:12px;margin-left:6px}
.sie h4{margin:8px 0 2px;font-size:13px;text-transform:uppercase;letter-spacing:.02em;color:#444}
.yearnav{display:flex;gap:10px;flex-wrap:wrap;margin:8px 0 14px}
.yearnav a{border:1px solid #cfd8e3;border-radius:999px;padding:3px 12px;font-size:13px}
.yearnav a.cur{background:#0b57d0;color:#fff;border-color:#0b57d0}
.note{background:#f7f8fa;border-left:3px solid #9bb0c9;padding:8px 12px;margin:12px 0;font-size:14px}
.snip{color:#333;font-size:13px;background:#f6f8fa;padding:6px 8px;border-radius:6px;margin-top:4px;white-space:pre-wrap}
.tag{display:inline-block;font-size:11px;color:#555;border:1px solid #ccc;border-radius:4px;padding:0 5px;margin-right:5px}
"""


# ---------------------------------------------------------------- data helpers
def year_dirs():
    return sorted(d for d in os.listdir(ROOT) if d.endswith("Z") and os.path.isdir(os.path.join(ROOT, d)))


def short_year(y):
    return y[:-1]


def year_index(year):
    if year in _index_cache:
        return _index_cache[year]
    rows = []
    p = os.path.join(ROOT, year, "INDEX.csv")
    if os.path.exists(p):
        rows = list(csv.DictReader(open(p, newline="")))
    _index_cache[year] = rows
    return rows


def wd_meta():
    if not _wd_cache:
        p = os.path.join(META, "wd.json")
        if os.path.exists(p):
            _wd_cache.update(json.load(open(p)))
    return _wd_cache


def find_rows(year, l1=None, l2=None, l3=None, title=None, contains=None):
    out = []
    for r in year_index(year):
        if l1 is not None and r["l1"] != l1:
            continue
        if l2 is not None and r["l2"] != l2:
            continue
        if l3 is not None and r["l3"] != l3:
            continue
        if title is not None and r["title"] != title:
            continue
        if contains and contains.lower() not in (r["title"] + " " + r["l3"]).lower():
            continue
        out.append(r)
    return out


def page_link(year, r):
    return f"/{year}/sie/{r['file']}"


def esc(s):
    return html.escape(s or "")


# ---------------------------------------------------------------- chrome
def nav(active=""):
    ys = " ".join(f'<a class="{"cur" if active == y else ""}" href="/browse/{y}">{short_year(y)}</a>' for y in year_dirs())

    def a(href, label):
        return f'<a class="{"cur" if active == href else ""}" href="{href}">{label}</a>'

    return (f'<nav class="top"><b><a href="/" style="color:#111">Nissan Z (RZ34) docs</a></b>'
            f'<span class="muted">manuals:</span> {ys} '
            f'{a("/wiring", "Wiring diagrams")} {a("/can", "CAN guide")} {a("/can-map", "CAN map")} {a("/tsbs", "TSBs")} '
            f'{a("/search", "Search")}</nav>')


def page(title, body, active=""):
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(title)}</title><style>{CSS}</style></head><body>{nav(active)}{body}</body></html>')


# ---------------------------------------------------------------- landing
KEY_PAGES = [
    ("EPS — system description & CAN signal flow", "STEERING", "STEERING CONTROL SYSTEM", "System Description"),
    ("EPS — dealer-tool functions (CONSULT: Re/programming, Configuration)", "STEERING", "STEERING CONTROL SYSTEM", "CONSULT Function"),
    ("EPS — module replacement / programming procedure", "STEERING", "STEERING CONTROL SYSTEM", "Work Procedure"),
    ("EPS — DTC index", "STEERING", "STEERING CONTROL SYSTEM", "DTC Index"),
    ("CAN — bus map (which ECU on which CAN)", None, "LAN SYSTEM", "CAN System Specification Chart"),
    ("CAN — signal chart (who sends what to whom)", None, "LAN SYSTEM", "CAN Communication Signal Chart"),
    ("CAN — bus system description (gateways)", None, "LAN SYSTEM", "System Description"),
    ("BCM — configuration list (Nissan 'setting items' example)", "ELECTRICAL & POWER CONTROL", "BODY CONTROL SYSTEM", "Configuration list"),
]


def root_page():
    years = year_dirs()
    latest = "2026Z" if "2026Z" in years else (years[-1] if years else "2025Z")
    tiles = "".join(
        f'<a class="tile" href="/browse/{y}"><b>{short_year(y)} service manual</b><div>{len(year_index(y)):,} sections — browse by category (engine, transmission, brakes, steering, body, electrical, driver assistance…)</div></a>'
        for y in years)
    tiles += ('<a class="tile" href="/wiring"><b>Wiring diagrams (WD)</b><div>Every per-system wiring-diagram PDF, grouped by section — circuit diagram + connector pinouts</div></a>'
              '<a class="tile" href="/can"><b>CAN bus topology</b><div>Which bus connects which modules, the CAN signal chart, and the CAN wiring PDFs</div></a>'
              '<a class="tile" href="/can-map"><b>CAN map — interactive</b><div>Click the modules; see where openpilot taps in, what a MITM would be, why OBD alone can’t do it</div></a>'
              '<a class="tile" href="/tsbs"><b>TSBs (84)</b><div>Z-applicable Technical Service Bulletins, TechTalk notes and campaigns</div></a>')

    key = []
    for label, l1, l2, title in KEY_PAGES:
        rows = find_rows(latest, l1=l1, l2=l2, title=title)[:2]
        for r in rows:
            ctx = f'{esc(r["l1"])} › {esc(r["l2"])} › {esc(r["l3"])}'
            key.append(f'<tr><td>{esc(label)}</td><td><a href="{page_link(latest, r)}">{esc(title)}</a> <span class="muted">{ctx} · {esc(r["sie_number"])}</span></td></tr>')
    keyrows = "".join(key)

    body = f"""
<h1>Nissan Z (RZ34) — factory service documentation</h1>
<div class="muted">Nissan TechInfo service manuals 2023–2027, all Z TSBs, wiring-diagram PDFs. Captured 2026-12-15. Personal copy — Access-gated.</div>
<form class="search" action="/search" method="get"><input type="search" name="q" placeholder="Search every manual: turbocharger removal, spark plug, EPS assist request, DTC C1602, CAN…"><button>Search</button></form>

<div class="note"><b>What is here?</b> These are the real factory service manuals (ESM) exactly as Nissan publishes them in the TechInfo web viewer: one HTML page per procedure/spec section, plus the illustration GIFs and the per-system wiring-diagram PDFs.
The original viewer is a frames-and-menu app; this version works on plain links and has full-text search. <b>Use the tiles below</b> — you never need to know the internal folder layout.</div>

<div class="grid">{tiles}</div>

<h2>Where things live — the short version</h2>
<table>
<tr><th>You want…</th><th>Go to</th></tr>
<tr><td>Anything written in the manual (repairs, torque values, procedures, DTCs)</td><td><b>Browse by section</b> (pick a year above) — same categories as the printed manual: ENGINE, TRANSMISSION &amp; DRIVELINE, BRAKES, STEERING, SUSPENSION, BODY, ELECTRICAL &amp; POWER CONTROL, DRIVER ASSISTANCE…</td></tr>
<tr><td>Wiring diagram for one system (EPS, CAN, headlamps, …)</td><td><b><a href="/wiring">Wiring diagrams</a></b> — one PDF per system, linked where the section's "Wiring Diagram" page says "Click link to Wiring Diagram". PDF page 1 = circuit; following pages = connector pinout tables (pin no., wire colour, signal).</td></tr>
<tr><td>Which ECU talks on which CAN bus / who sends signal X</td><td><b><a href="/can">CAN topology</a></b> — bus map, signal chart, gateway description, CAN wiring PDFs.</td></tr>
<tr><td>Known issues, fixes, service bulletins</td><td><b><a href="/tsbs">TSBs</a></b> (PDFs, 84 Z-applicable).</td></tr>
<tr><td>Anything — you don't know the section</td><td>The <b>search box above</b> — searches the text of every page in all years.</td></tr>
</table>

<h2>Key pages for the openpilot port (shown for {short_year(latest)})</h2>
<table>{keyrows}</table>
<div class="muted">Also: <a href="/FINDINGS.md">FINDINGS.md</a> (what the ESM answered), <a href="/INDEX_ALL_YEARS.csv">INDEX_ALL_YEARS.csv</a> (section index, all years).</div>

<h2>About the odd folder names (<code>com.renault.intran.SIE104/</code> …)</h2>
<div class="note">Folders like <code>com.renault.intran.SIE104</code>, <code>SIE201</code>, <code>SIE111</code> and files like <code>SIEMDU-01204378.html</code>
are the internal storage of Nissan's ESM platform (the Renault–Nissan Alliance documentation system): <b>SIE</b> = "Service Information Element" (one page),
and <code>SIE101…SIE502</code> just group pages by page template. <code>MRDesc</code> = description/precaution pages, <code>MRProc</code> = procedure pages,
<code>Illustration2D</code> = images, <code>images/WD_pdf</code> = wiring diagrams, <code>Pictogram</code> = icons.
The names mean nothing for reading the manual — <b>use Browse by section / Wiring / CAN</b>, which translate them into real section names and titles.
If you land in a raw folder anyway, the pages still open normally (top bar Home is the way back).</div>

<h2>Coverage notes</h2>
<ul class="muted">
<li>All five manuals are complete: 2023–2027, 30,127 pages total, illustrations and wiring PDFs included.</li>
<li>4 wiring-diagram PDFs are broken references on Nissan's side (their server returns an Error page): 2024 jtmij1039gb / jtmij1040gb, 2026 jtmib0930gb / jtmib0931gb — the POWER SUPPLY, GROUND &amp; CIRCUIT ELEMENTS diagrams.</li>
<li>These are copies of Nissan's pages — no editing, no interpretation. For the openpilot port read FINDINGS.md in the project repo.</li>
</ul>
"""
    return page("Nissan Z (RZ34) docs", body)


# ---------------------------------------------------------------- browse
def browse_page(year):
    rows = year_index(year)
    l1s, tree = [], {}
    for r in rows:
        l1, l2, l3 = r["l1"], r["l2"], r["l3"]
        if l1 not in tree:
            tree[l1] = {}
            l1s.append(l1)
        tree[l1].setdefault(l2, {}).setdefault(l3, []).append(r)

    parts = [f'<h1>{short_year(year)} Nissan Z Service Manual</h1>'
             f'<div class="muted">{len(rows):,} sections — same organisation as the printed manual. Click a category to open it; the filter narrows by title while keeping the tree.</div>']
    parts.append('<div class="yearnav">' + "".join(f'<a class="{"cur" if y == year else ""}" href="/browse/{y}">{short_year(y)}</a>' for y in year_dirs()) + '</div>')
    parts.append('<input type="text" id="filt" placeholder="Filter section titles in this manual (e.g. turbo, wiring, seat, DTC)…" style="width:100%;padding:9px 12px;margin:4px 0 14px">')
    parts.append('<div id="tree">')
    for l1 in l1s:
        n = sum(len(v) for l2 in tree[l1].values() for v in l2.values())
        parts.append(f'<details class="l1"><summary>{esc(l1)} <span class="cnt">{n} pages</span></summary><div class="sie">')
        for l2, l3s in tree[l1].items():
            n2 = sum(len(v) for v in l3s.values())
            parts.append(f'<details><summary>{esc(l2)} <span class="cnt">{n2}</span></summary>')
            for l3, items in l3s.items():
                parts.append(f'<h4>{esc(l3)}</h4><ul class="pages">')
                for r in items:
                    f = f'{l1} {l2} {l3} {r["title"]} {r["sie_number"]}'.lower()
                    parts.append(f'<li data-f="{esc(f)}"><a href="{page_link(year, r)}">{esc(r["title"])}</a><span class="id">{esc(r["sie_number"])}</span></li>')
                parts.append('</ul>')
            parts.append('</details>')
        parts.append('</div></details>')
    parts.append('</div>')
    parts.append("""<script>
const filt=document.getElementById('filt');
filt.addEventListener('input',()=>{
  const q=filt.value.trim().toLowerCase();
  document.querySelectorAll('#tree li').forEach(li=>{
    if(!q){ li.style.display=''; return; }
    li.style.display = li.dataset.f.includes(q) ? '' : 'none';
  });
  if(q){ document.querySelectorAll('#tree details').forEach(d=>{
    const has=[...d.querySelectorAll('li')].some(li=>li.style.display!=='none');
    if(has) d.open=true;
  }); }
});
</script>""")
    return page(f"{short_year(year)} Z service manual — browse", "".join(parts), active=year)


# ---------------------------------------------------------------- wiring
def wiring_page(year=None):
    meta = wd_meta()
    years = [year] if year else [y for y in year_dirs() if y in meta]
    parts = ['<h1>Wiring diagrams</h1>',
             '<div class="muted">Every per-system wiring-diagram PDF in the manual (the ESM "WD_pdf" files). Page 1 is the circuit; the following pages are connector pinout tables '
             '(pin no., wire colour, signal name). For the CAN bus diagrams see <a href="/can">CAN topology</a>.</div>']
    parts.append('<div class="yearnav"><a class="' + ("cur" if year is None else "") + '" href="/wiring">all years</a>' +
                 "".join(f'<a class="{"cur" if year == y else ""}" href="/wiring/{y}">{short_year(y)}</a>' for y in year_dirs() if y in meta) + '</div>')
    for y in years:
        items = meta.get(y, [])
        parts.append(f'<details {"open" if year else ""}><summary>{short_year(y)} — {len(items)} diagram links ({len({i["pdf"] for i in items})} PDFs)</summary>')
        by1 = {}
        for it in items:
            by1.setdefault(it["l1"], []).append(it)
        for l1, its in by1.items():
            parts.append(f'<h3>{esc(l1)}</h3><table>')
            seen = set()
            for it in its:
                key = (it["l2"], it["l3"], it["pdf"])
                if key in seen:
                    continue
                seen.add(key)
                pdf = it["pdf"]
                exists = os.path.exists(os.path.join(ROOT, y, "sie", "images", "WD_pdf", pdf))
                link = (f'<a href="/{y}/sie/images/WD_pdf/{html.escape(pdf)}">{html.escape(pdf)}</a>' if exists
                        else f'<span class="muted">{html.escape(pdf)} (missing)</span>')
                parts.append(f'<tr><td><b>{esc(it["l2"])}</b></td><td>{esc(it["l3"])} — {esc(it["title"])}</td>'
                             f'<td>{link} <span class="muted">[<a href="/{y}/sie/{esc(it["file"])}">page</a>]</span></td></tr>')
            parts.append('</table>')
        parts.append('</details>')
    return page("Wiring diagrams — Nissan Z", "".join(parts), active="/wiring")


# ---------------------------------------------------------------- CAN topology
CAN_PAGE_TITLES = ["System Description", "System Diagram", "CAN System Specification Chart",
                   "CAN Communication Signal Chart", "How to Use CAN Communication Signal Chart",
                   "CAN Communication Control Circuit", "CAN Diagnosis with CONSULT",
                   "Vehicle CAN Communication Circuit", "ITS CAN Communication Circuit",
                   "Chassis CAN Communication Circuit", "IT CAN Communication Circuit",
                   "Diagnostic CAN Communication Circuit", "Component Description", "Component Parts Location"]


def can_page():
    years = year_dirs()
    parts = ['<h1>CAN bus topology — the Z\'s networks</h1>',
             '<div class="note"><b>Interactive map:</b> <a href="/can-map"><b>CAN topology &amp; where openpilot hooks in →</b></a> — click the modules, switch scenarios (OEM traffic / openpilot tap / OEM-harness contrast / OBD-only).</div>',
             '<div class="muted">From the service manual "CAN System Specification Chart" + "CAN System Description". The Z has five CAN networks joined by two bridges.</div>',
             '<div class="card"><b>8CH CAN gateway</b> bridges <b>Vehicle CAN ↔ IT CAN ↔ Diagnostic CAN</b> (the OBD-II socket is on the Diagnostic CAN side).<br>'
             '<b>ADAS control unit</b> bridges <b>Vehicle CAN ↔ ITS CAN ↔ Chassis CAN</b>.</div>',
             '<table><tr><th>Bus</th><th>Modules on it</th></tr>'
             '<tr><td><b>Vehicle CAN</b></td><td>ECM · ADAS control unit · airbag · BCM · combination meter · steering angle sensor · TPMS · 8CH CAN gateway · electric shift · A/C amp · BOSE amp (if fitted) · ABS · <b>power steering control module (EPS)</b> · TCM · IPDM E/R</td></tr>'
             '<tr><td><b>ITS CAN</b></td><td>ADAS control unit · side radar LH/RH · front camera unit ("LANE") · sonar control unit</td></tr>'
             '<tr><td><b>Chassis CAN</b></td><td>ADAS control unit · distance sensor (radar)</td></tr>'
             '<tr><td><b>IT CAN</b></td><td>8CH CAN gateway · AV control unit · TCU</td></tr>'
             '<tr><td><b>Diagnostic CAN</b></td><td>8CH CAN gateway · data link connector (OBD-II)</td></tr></table>']

    parts.append('<h2>CAN wiring diagrams (PDF)</h2><table>')
    for y in years:
        for it in wd_meta().get(y, []):
            if it["l2"] == "LAN SYSTEM":
                parts.append(f'<tr><td>{short_year(y)}</td><td>{esc(it["l3"])} — {esc(it["title"])}</td>'
                             f'<td><a href="/{y}/sie/images/WD_pdf/{html.escape(it["pdf"])}">{html.escape(it["pdf"])}</a></td></tr>')
    parts.append('</table>')

    parts.append('<h2>CAN pages in the manual (per year)</h2>')
    parts.append('<div class="muted">The chart pages are the ones you want: the <b>Specification Chart</b> gives the bus ↔ module matrix; the <b>Signal Chart</b> says which ECU transmits each signal and which receive it; the <b>Communication Circuit</b> pages list main/branch lines with fault references.</div>')
    open_year = "2026Z" if "2026Z" in years else (years[-1] if years else "")
    order = {"CAN": 0, "CAN FUNDAMENTAL": 1, "CAN GATEWAY": 2}
    for y in years:
        picks = [r for r in year_index(y) if r["l2"] == "LAN SYSTEM" and r["l3"] in order and r["title"] in CAN_PAGE_TITLES]
        if not picks:
            continue
        picks.sort(key=lambda r: (order.get(r["l3"], 9), CAN_PAGE_TITLES.index(r["title"]) if r["title"] in CAN_PAGE_TITLES else 99))
        parts.append(f'<details {"open" if y == open_year else ""}><summary>{short_year(y)} — {len(picks)} CAN pages</summary><ul class="pages">')
        for r in picks:
            parts.append(f'<li>[{esc(r["l3"])}] <a href="{page_link(y, r)}">{esc(r["title"])}</a><span class="id">{esc(r["sie_number"])}</span></li>')
        parts.append('</ul></details>')
    return page("CAN topology — Nissan Z", "".join(parts), active="/can")


# ---------------------------------------------------------------- TSBs
def tsbs_page():
    rows = []
    p = os.path.join(ROOT, "tsbs", "INDEX.csv")
    if os.path.exists(p):
        rows = list(csv.DictReader(open(p, newline="")))
    parts = [f'<h1>Z TSBs, TechTalk &amp; campaigns ({len(rows)})</h1>',
             '<div class="muted">Nissan North America documents whose applicability includes the Z (2023+). docType: SB = service bulletin, TT = TechTalk, CP = campaign.</div>',
             '<table><tr><th>Type</th><th>Ref</th><th>Title</th><th>Z years</th><th>PDF</th></tr>']
    for r in rows:
        parts.append(f'<tr><td><span class="tag">{esc(r["docType"])}</span></td><td>{esc(r["ref"])}</td>'
                     f'<td><a href="/tsbs/Z/{html.escape(r["file"])}">{esc(r["title"])}</a><div class="muted">{esc(r["section"])}</div></td>'
                     f'<td class="muted">{esc(r["z_years"])}</td><td><a href="/tsbs/Z/{html.escape(r["file"])}">open</a></td></tr>')
    parts.append('</table>')
    return page("Z TSBs — Nissan Z docs", "".join(parts), active="/tsbs")


# ---------------------------------------------------------------- search
def do_search(q, max_per_year=25):
    ql = q.lower()
    out = []
    for y in year_dirs():
        rows = {r["sie_number"]: r for r in year_index(y)}
        tp = os.path.join(ROOT, y, "TEXT.txt")
        if not os.path.exists(tp):
            continue
        try:
            text = _search_cache.get(tp)
            if text is None:
                text = _search_cache[tp] = open(tp, errors="ignore").read()
        except Exception:
            continue
        matches = list(re.finditer(r"\n===== \[(.*?)\] (.*?) \((.*?)\) =====\n", text))
        count = 0
        for i, m in enumerate(matches):
            body = text[m.end(): matches[i + 1].start() if i + 1 < len(matches) else len(text)]
            idx = body.lower().find(ql)
            if idx < 0 and ql not in m.group(2).lower():
                continue
            tid = m.group(3)
            row = rows.get(tid)
            if not row:
                continue
            snippet = ""
            if idx >= 0:
                s = max(0, idx - 120)
                snippet = body[s: idx + 220].replace("\n", " ").strip()
            out.append({"year": y, "path": f"/{y}/sie/{row['file']}", "title": esc(m.group(2)),
                        "ctx": esc(f"{m.group(1)} ({tid})"), "snippet": esc(snippet)})
            count += 1
            if count >= max_per_year:
                break
    return out


def search_page(q, results):
    qh = esc(q)
    parts = [f'<h1>Search</h1><form class="search" action="/search" method="get"><input type="search" name="q" value="{qh}" placeholder="Search all manuals…" autofocus><button>Search</button></form>'
             '<div class="muted">Full-text over 2023–2026. Results grouped by year; click to open the original ESM page.</div>']
    if q and not results:
        parts.append('<p>No matches.</p>')
    last_year = None
    for r in results:
        if r["year"] != last_year:
            parts.append(f'<h2>{short_year(r["year"])}</h2>')
            last_year = r["year"]
        parts.append(f'<div class="card"><a href="{r["path"]}"><b>{r["title"]}</b></a>'
                     f'<div class="muted">{r["ctx"]}</div>' + (f'<div class="snip">{r["snippet"]}</div>' if r["snippet"] else "") + '</div>')
    return page("Search — Nissan Z docs", "".join(parts), active="/search")


# ---------------------------------------------------------------- raw folder listing
def listing_page(path, entries):
    title = esc(path)
    parts = []
    for n in entries:
        isdir = os.path.isdir(os.path.join(ROOT, path.lstrip("/"), n))
        href = os.path.join(path, n).replace("//", "/") + ("/" if isdir else "")
        parts.append(f'<tr><td><a href="{html.escape(href)}">{html.escape(n)}{"/" if isdir else ""}</a></td></tr>')
    body = (f'<h1>Index of {title}</h1><div class="note">Raw ESM folder view. Names like <code>com.renault.intran.SIE104</code> are internal template folders — '
            f'use <a href="/">Home</a> → Browse by section, or <a href="/wiring">Wiring diagrams</a> / <a href="/can">CAN topology</a> for real section names.</div>'
            f'<p><a href="../">..</a></p><table>{"".join(parts)}</table>')
    return page(f"Index of {path}", body)


# ---------------------------------------------------------------- server
class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def log_message(self, format, *args):
        pass

    def _authed(self):
        return bool(self.headers.get("Cf-Access-Authenticated-User-Email")
                    or self.headers.get("Cf-Access-Jwt-Assertion"))

    def _deny(self):
        self.send_response(403)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"403 - via Cloudflare Access only\n")

    def _send(self, body, status=200, ctype="text/html; charset=utf-8"):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._authed():
            return self._deny()
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if path == "/search":
            q = urllib.parse.parse_qs(parsed.query).get("q", [""])[0].strip()
            return self._send(search_page(q, do_search(q)) if q else search_page("", []))
        if path == "/wiring" or path.startswith("/wiring/"):
            y = path.split("/wiring/")[1].strip("/") if path.startswith("/wiring/") else None
            if y and y not in year_dirs():
                return self._send(page("not found", "<h1>No such year</h1>"), 404)
            return self._send(wiring_page(y))
        if path == "/can":
            return self._send(can_page())
        if path in ("/can-map", "/can-map/"):
            cm = os.path.join(os.path.dirname(os.path.abspath(__file__)), "can_map.html")
            if os.path.exists(cm):
                return self._send(open(cm, encoding="utf-8").read())
            return self._send(page("not found", "<h1>can_map.html is missing</h1>"), 404)
        if path == "/tsbs":
            return self._send(tsbs_page())
        if path.startswith("/browse/"):
            y = path.split("/browse/")[1].strip("/")
            if y not in year_dirs():
                return self._send(page("not found", "<h1>No such year</h1>"), 404)
            return self._send(browse_page(y))
        if path in ("/", "/index.html") and not os.path.exists(os.path.join(ROOT, "index.html")):
            return self._send(root_page())
        fs = os.path.join(ROOT, path.lstrip("/"))
        if os.path.isdir(fs):
            names = sorted(os.listdir(fs))
            return self._send(listing_page(path if path.endswith("/") else path + "/", names))
        super().do_GET()

    def do_HEAD(self):
        if not self._authed():
            return self._deny()
        super().do_HEAD()

    def guess_type(self, path):
        if path.lower().endswith(".md"):
            return "text/plain; charset=utf-8"
        return super().guess_type(path)


if __name__ == "__main__":
    os.chdir(ROOT)
    srv = ThreadingHTTPServer(BIND, Handler)
    print(f"serving {ROOT} on http://{BIND[0]}:{BIND[1]}")
    srv.serve_forever()
