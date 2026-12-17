#!/usr/bin/env python3
"""Nissan Z ESM docs site — public (derived data) + private (/private, the copyrighted manual library).

Public (no auth):   /  /can  /can-map  /findings  /harness  /port  /bench  /robots.txt
Private (/private, Cloudflare Access Google only, origin requires the Access header):
  /private/              library home
  /private/browse/<year> section tree
  /private/wiring[/<yr>] wiring-diagram PDF index
  /private/can           CAN guide (with private links)
  /private/tsbs          TSB index
  /private/search?q=     full-text search
  /private/<year>Z/...   raw ESM pages + illustrations + PDFs
Bind 127.0.0.1:8787 (only the cloudflared tunnel reaches it).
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
PROJ = "/home/user/projects/nissan-z-openpilot"
BIND = ("127.0.0.1", 8787)
PRIV = "/private"
ACCESS_LOGOUT = "https://4xavior.cloudflareaccess.com/cdn-cgi/access/logout"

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
nav.top .right{margin-left:auto;display:flex;gap:10px;align-items:center}
nav.top a.signin{border:1px solid #0b57d0;background:#0b57d0;color:#fff;border-radius:8px;padding:5px 12px;font-size:13px;font-weight:600}
nav.top a.signin:hover{text-decoration:none;background:#0a4ab0}
nav.top a.ghost{border:1px solid #cfd8e3;border-radius:8px;padding:5px 10px;font-size:13px}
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
pre{background:#f6f8fa;border:1px solid #e5e8eb;border-radius:8px;padding:10px 12px;overflow-x:auto;font-size:12.5px;line-height:1.45}
pre code{background:none;padding:0}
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
.callout{background:#fff4e6;border-left:3px solid #d9480f;padding:10px 14px;margin:14px 0;font-size:14.5px;border-radius:0 8px 8px 0}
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


def page_link(base, year, r):
    return f"{base}/{year}/sie/{r['file']}"


def esc(s):
    return html.escape(s or "")


# ---------------------------------------------------------------- tiny markdown -> html (public docs)
def md_inline(s):
    s = html.escape(s)
    s = re.sub(r"`([^`]+)`", lambda m: "<code>" + m.group(1) + "</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", lambda m: f'<a href="{html.escape(m.group(2))}">{m.group(1)}</a>', s)
    return s


def md2html(text):
    lines = text.split("\n")
    out, i, n = [], 0, len(lines)
    while i < n:
        ln = lines[i]
        if ln.startswith("```"):
            j = i + 1
            buf = []
            while j < n and not lines[j].startswith("```"):
                buf.append(lines[j]); j += 1
            out.append("<pre><code>" + html.escape("\n".join(buf)) + "</code></pre>")
            i = j + 1
            continue
        if ln.startswith("#"):  # heading
            m = re.match(r"^(#{1,4})\s*(.*)$", ln)
            lvl = min(4, len(m.group(1)) + (0 if len(m.group(1)) > 1 else 1))
            out.append(f"<h{max(2, len(m.group(1)))}>{md_inline(m.group(2))}</h{max(2, len(m.group(1)))}>")
            i += 1
            continue
        if ln.strip().startswith("|") and i + 1 < n and re.match(r"^\s*\|?[\s:|-]+\|?\s*$", lines[i + 1] or ""):
            # table
            def cells(x):
                x = x.strip()
                if x.startswith("|"): x = x[1:]
                if x.endswith("|"): x = x[:-1]
                return [c.strip() for c in x.split("|")]
            hdr = cells(ln); i += 2
            rows = []
            while i < n and lines[i].strip().startswith("|"):
                rows.append(cells(lines[i])); i += 1
            t = "<table><tr>" + "".join(f"<th>{md_inline(c)}</th>" for c in hdr) + "</tr>"
            for r in rows:
                t += "<tr>" + "".join(f"<td>{md_inline(c)}</td>" for c in r) + "</tr>"
            out.append(t + "</table>")
            continue
        if re.match(r"^\s*[-*]\s+", ln):
            items = []
            while i < n and re.match(r"^\s*[-*]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*]\s+", "", lines[i])); i += 1
            out.append("<ul>" + "".join(f"<li>{md_inline(x)}</li>" for x in items) + "</ul>")
            continue
        if ln.strip() == "":
            i += 1
            continue
        # paragraph
        buf = []
        while i < n and lines[i].strip() and not lines[i].startswith("#") and not lines[i].startswith("```") \
                and not re.match(r"^\s*[-*]\s+", lines[i]) and not lines[i].strip().startswith("|"):
            buf.append(lines[i].strip()); i += 1
        out.append("<p>" + md_inline(" ".join(buf)) + "</p>")
    return "\n".join(out)


PUBLIC_DOCS = {
    "findings": ("ESM findings — Nissan Z (RZ34)", os.path.join(ROOT, "FINDINGS.md")),
    "harness": ("Harness & connection plan", os.path.join(PROJ, "docs", "HARNESS.md")),
    "port": ("openpilot port plan", os.path.join(PROJ, "port", "PORT_PLAN.md")),
    "bench": ("Bench plan", os.path.join(PROJ, "bench", "BENCH_PLAN.md")),
}


# ---------------------------------------------------------------- chrome
def nav(active="", base="", signed_in=False, email=""):
    if base == PRIV:
        ys = " ".join(f'<a class="{"cur" if active == y else ""}" href="{PRIV}/browse/{y}">{short_year(y)}</a>' for y in year_dirs())

        def a(href, label):
            return f'<a class="{"cur" if active == href else ""}" href="{PRIV}{href}">{label}</a>'

        right = (f'<span class="muted">{esc(email)}</span> ' if email else "") + f'<a class="ghost" href="{ACCESS_LOGOUT}">Sign out</a>'
        return (f'<nav class="top"><b><a href="{PRIV}/" style="color:#111">Library</a></b>'
                f'<span class="muted">manuals:</span> {ys} '
                f'{a("/wiring", "Wiring diagrams")} {a("/tsbs", "TSBs")} <a href="/can">CAN guide</a> <a href="/can-map">CAN map</a> {a("/search", "Search")} '
                f'<span class="right"><a class="ghost" href="/">← Public site</a> {right}</span></nav>')

    def pa(href, label):
        return f'<a class="{"cur" if active == href else ""}" href="{href}">{label}</a>'

    if signed_in:
        right = (f'<span class="muted">{esc(email)}</span> ' if email else "") + \
                f'<a class="signin" href="{PRIV}/">Library →</a> <a class="ghost" href="{ACCESS_LOGOUT}">Sign out</a>'
    else:
        right = f'<a class="signin" href="{PRIV}/">Sign in</a>'
    return (f'<nav class="top"><b><a href="/" style="color:#111">Nissan Z (RZ34) — openpilot port</a></b>'
            f'{pa("/can-map", "CAN map")} {pa("/can", "CAN guide")} {pa("/findings", "Findings")} '
            f'{pa("/harness", "Harness")} {pa("/port", "Port plan")} {pa("/bench", "Bench plan")} '
            f'<span class="right">{right}</span></nav>')


def page(title, body, active="", base="", signed_in=False, email=""):
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(title)}</title><style>{CSS}</style></head><body>{nav(active, base, signed_in, email)}{body}</body></html>')


# ---------------------------------------------------------------- public pages
def public_home(signed_in=False, email=""):
    tiles = (
        '<a class="tile" href="/can-map"><b>CAN map — interactive</b><div>Five CAN networks, two gateways, clickable modules — and the four scenarios: OEM traffic · openpilot direct-rack tap · OEM-harness contrast · why OBD-only fails</div></a>'
        '<a class="tile" href="/can"><b>CAN topology guide</b><div>Bus ↔ module map from the ESM CAN System Specification Chart, signal flow, and the CAN pages per manual year</div></a>'
        '<a class="tile" href="/findings"><b>ESM findings</b><div>What the 2023–2027 service manuals answer: EPS config is part-number only, no lane-keep anywhere, CAN signal flow, pinout, DTCs</div></a>'
        '<a class="tile" href="/harness"><b>Harness &amp; connection</b><div>Why comma\'s Nissan harness doesn\'t fit; the Vehicle-CAN tap at the 8CH CAN gateway M109 (pin 9 CAN-H / pin 10 CAN-L)</div></a>'
        '<a class="tile" href="/port"><b>Port plan</b><div>Capture → opendbc skeleton → in-car inject → port. Phases and open questions</div></a>'
        '<a class="tile" href="/bench"><b>Bench / test plan</b><div>What to buy, wiring, ordered test sequence (listen → UDS → emulate → inject 0x169)</div></a>'
    )
    lib = ('<a class="tile" href="/private/" style="border-color:#0b57d0;background:#eef4ff"><b>Service manual library →</b>'
           '<div>Nissan\'s copyrighted service information — 5 manuals 2023–2027 (30,127 sections), wiring-diagram PDFs, 84 TSBs, full-text search. Google sign-in required.</div></a>')
    return page("Nissan Z (RZ34) — openpilot port", f"""
<h1>Nissan Z (RZ34) + openpilot — the CAN / EPS story</h1>
<div class="muted">Derived data from the 2023–2027 Nissan Z factory service manuals and CAN topology work, for the project to run openpilot on the RZ34 via a direct-rack steer-command tap. Source: <a href="https://github.com/dkiiv/nissan-z-openpilot">dkiiv/nissan-z-openpilot</a>.</div>

<div class="callout"><b>What is public and what is private.</b> Everything on this public section is derived data (CAN maps, findings, plans) — no copyrighted material.
The factory service manuals themselves (Nissan TechInfo, © Nissan) live in the <b>sign-in-only library</b>: use the <a href="/private/"><b>Sign in</b></a> button (top right, Google via Cloudflare Access).</div>

<div class="grid">{tiles}{lib}</div>

<h2>The one-paragraph version</h2>
<p>The Z's <b>EPS (power steering control module)</b> sits on <b>Vehicle CAN</b> and listens to engine status + EPS assist request (ECM), drive mode (BCM), vehicle speed (ABS) and steering angle (STRG). There is <b>no lane-keep anywhere in the car</b> — the front camera's "detected lane condition" ends at the ADAS control unit. So the plan is not an OEM-style MITM harness: openpilot <b>taps Vehicle CAN</b> (at the 8CH CAN gateway connector M109), listens to the whole bus, and <b>transmits the Nissan 0x169 LKAS frame</b> to the EPS itself. See the <a href="/can-map">interactive CAN map</a> for the picture.</p>
""", signed_in=signed_in, email=email)


def public_404(signed_in=False, email=""):
    return page("Not found", '<h1>Not found</h1><p>That path is not on the public site.</p>'
                f'<p>Public: <a href="/can-map">CAN map</a> · <a href="/can">CAN guide</a> · <a href="/findings">Findings</a> · <a href="/harness">Harness</a> · <a href="/port">Port plan</a> · <a href="/bench">Bench plan</a></p>'
                f'<p>The service-manual library is behind sign-in: <a href="{PRIV}/">Library →</a></p>', signed_in=signed_in, email=email)


# ---------------------------------------------------------------- landing (private library)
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


def root_page(base=PRIV, signed_in=True, email=""):
    years = year_dirs()
    latest = "2026Z" if "2026Z" in years else (years[-1] if years else "2025Z")
    tiles = "".join(
        f'<a class="tile" href="{base}/browse/{y}"><b>{short_year(y)} service manual</b><div>{len(year_index(y)):,} sections — browse by category (engine, transmission, brakes, steering, body, electrical, driver assistance…)</div></a>'
        for y in years)
    tiles += (f'<a class="tile" href="{base}/wiring"><b>Wiring diagrams (WD)</b><div>Every per-system wiring-diagram PDF, grouped by section — circuit diagram + connector pinouts</div></a>'
              f'<a class="tile" href="{base}/tsbs"><b>TSBs (84)</b><div>Z-applicable Technical Service Bulletins, TechTalk notes and campaigns</div></a>'
              '<a class="tile" href="/can-map"><b>CAN map — interactive</b><div>Click the modules; see where openpilot taps in, what a MITM would be, why OBD alone can’t do it</div></a>'
              '<a class="tile" href="/can"><b>CAN bus topology</b><div>Which bus connects which modules, the CAN signal chart, and the CAN wiring PDFs</div></a>')

    key = []
    for label, l1, l2, title in KEY_PAGES:
        rows = find_rows(latest, l1=l1, l2=l2, title=title)[:2]
        for r in rows:
            ctx = f'{esc(r["l1"])} › {esc(r["l2"])} › {esc(r["l3"])}'
            key.append(f'<tr><td>{esc(label)}</td><td><a href="{page_link(base, latest, r)}">{esc(title)}</a> <span class="muted">{ctx} · {esc(r["sie_number"])}</span></td></tr>')
    keyrows = "".join(key)

    body = f"""
<h1>Nissan Z (RZ34) — service manual library</h1>
<div class="muted">Nissan TechInfo service manuals 2023–2027, all Z TSBs, wiring-diagram PDFs. Captured 2026-12-15. Personal copy (© Nissan) — signed-in only.</div>
<form class="search" action="{base}/search" method="get"><input type="search" name="q" placeholder="Search every manual: turbocharger removal, spark plug, EPS assist request, DTC C1602, CAN…"><button>Search</button></form>

<div class="note"><b>What is here?</b> The real factory service manuals (ESM) as Nissan publishes them in the TechInfo web viewer: one HTML page per procedure/spec section, plus illustration GIFs and the per-system wiring-diagram PDFs.
The original viewer is a frames-and-menu app; this version works on plain links and has full-text search. <b>Use the tiles above</b> — you never need to know the internal folder layout.</div>

<div class="grid">{tiles}</div>

<h2>Where things live — the short version</h2>
<table>
<tr><th>You want…</th><th>Go to</th></tr>
<tr><td>Anything written in the manual (repairs, torque values, procedures, DTCs)</td><td><b>Browse by section</b> (pick a year above) — same categories as the printed manual: ENGINE, TRANSMISSION &amp; DRIVELINE, BRAKES, STEERING, SUSPENSION, BODY, ELECTRICAL &amp; POWER CONTROL, DRIVER ASSISTANCE…</td></tr>
<tr><td>Wiring diagram for one system (EPS, CAN, headlamps, …)</td><td><b><a href="{base}/wiring">Wiring diagrams</a></b> — one PDF per system, linked where the section's "Wiring Diagram" page says "Click link to Wiring Diagram". PDF page 1 = circuit; following pages = connector pinout tables (pin no., wire colour, signal).</td></tr>
<tr><td>Which ECU talks on which CAN bus / who sends signal X</td><td><b><a href="/can">CAN topology</a></b> — bus map, signal chart, gateway description, CAN wiring PDFs. Interactive: <a href="/can-map">CAN map</a>.</td></tr>
<tr><td>Known issues, fixes, service bulletins</td><td><b><a href="{base}/tsbs">TSBs</a></b> (PDFs, 84 Z-applicable).</td></tr>
<tr><td>Anything — you don't know the section</td><td>The <b>search box above</b> — searches the text of every page in all years.</td></tr>
</table>

<h2>Key pages for the openpilot port (shown for {short_year(latest)})</h2>
<table>{keyrows}</table>
<div class="muted">Also: <a href="/findings">FINDINGS.html</a> (what the ESM answered, public), <a href="{base}/INDEX_ALL_YEARS.csv">INDEX_ALL_YEARS.csv</a> (section index, all years), <a href="{base}/FINDINGS.md">raw FINDINGS.md</a>.</div>

<h2>About the odd folder names (<code>com.renault.intran.SIE104/</code> …)</h2>
<div class="note">Folders like <code>com.renault.intran.SIE104</code>, <code>SIE201</code>, <code>SIE111</code> and files like <code>SIEMDU-01204378.html</code>
are the internal storage of Nissan's ESM platform (the Renault–Nissan Alliance documentation system): <b>SIE</b> = "Service Information Element" (one page),
and <code>SIE101…SIE502</code> just group pages by page template. <code>MRDesc</code> = description/precaution pages, <code>MRProc</code> = procedure pages,
<code>Illustration2D</code> = images, <code>images/WD_pdf</code> = wiring diagrams, <code>Pictogram</code> = icons.
The names mean nothing for reading the manual — <b>use Browse by section / Wiring / CAN</b>, which translate them into real section names and titles.</div>

<h2>Coverage notes</h2>
<ul class="muted">
<li>All five manuals are complete: 2023–2027, 30,127 pages total, illustrations and wiring PDFs included.</li>
<li>4 wiring-diagram PDFs are broken references on Nissan's side (their server returns an Error page): 2024 jtmij1039gb / jtmij1040gb, 2026 jtmib0930gb / jtmib0931gb — the POWER SUPPLY, GROUND &amp; CIRCUIT ELEMENTS diagrams.</li>
<li>These are copies of Nissan's pages — no editing. Derived data (public): <a href="/can-map">CAN map</a>, <a href="/findings">Findings</a>, <a href="/harness">Harness</a>, <a href="/port">Port plan</a>.</li>
</ul>
"""
    return page("Nissan Z (RZ34) — service manual library", body, base=base, signed_in=signed_in, email=email)


# ---------------------------------------------------------------- browse
def browse_page(year, base=PRIV):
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
    parts.append('<div class="yearnav">' + "".join(f'<a class="{"cur" if y == year else ""}" href="{base}/browse/{y}">{short_year(y)}</a>' for y in year_dirs()) + '</div>')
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
                    parts.append(f'<li data-f="{esc(f)}"><a href="{page_link(base, year, r)}">{esc(r["title"])}</a><span class="id">{esc(r["sie_number"])}</span></li>')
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
    return page(f"{short_year(year)} Z service manual — browse", "".join(parts), active=year, base=base)


# ---------------------------------------------------------------- wiring
def wiring_page(year=None, base=PRIV):
    meta = wd_meta()
    years = [year] if year else [y for y in year_dirs() if y in meta]
    parts = ['<h1>Wiring diagrams</h1>',
             '<div class="muted">Every per-system wiring-diagram PDF in the manual (the ESM "WD_pdf" files). Page 1 is the circuit; the following pages are connector pinout tables '
             '(pin no., wire colour, signal name). For the CAN bus diagrams see <a href="/can">CAN topology</a>.</div>']
    parts.append('<div class="yearnav"><a class="' + ("cur" if year is None else "") + f'" href="{base}/wiring">all years</a>' +
                 "".join(f'<a class="{"cur" if year == y else ""}" href="{base}/wiring/{y}">{short_year(y)}</a>' for y in year_dirs() if y in meta) + '</div>')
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
                link = (f'<a href="{base}/{y}/sie/images/WD_pdf/{html.escape(pdf)}">{html.escape(pdf)}</a>' if exists
                        else f'<span class="muted">{html.escape(pdf)} (missing)</span>')
                parts.append(f'<tr><td><b>{esc(it["l2"])}</b></td><td>{esc(it["l3"])} — {esc(it["title"])}</td>'
                             f'<td>{link} <span class="muted">[<a href="{base}/{y}/sie/{esc(it["file"])}">page</a>]</span></td></tr>')
            parts.append('</table>')
        parts.append('</details>')
    return page("Wiring diagrams — Nissan Z", "".join(parts), active="/wiring", base=base)


# ---------------------------------------------------------------- CAN topology (public by design)
CAN_PAGE_TITLES = ["System Description", "System Diagram", "CAN System Specification Chart",
                   "CAN Communication Signal Chart", "How to Use CAN Communication Signal Chart",
                   "CAN Communication Control Circuit", "CAN Diagnosis with CONSULT",
                   "Vehicle CAN Communication Circuit", "ITS CAN Communication Circuit",
                   "Chassis CAN Communication Circuit", "IT CAN Communication Circuit",
                   "Diagnostic CAN Communication Circuit", "Component Description", "Component Parts Location"]


def can_page(base="", signed_in=False, email=""):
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
                             f'<td><a href="{base}/{y}/sie/images/WD_pdf/{html.escape(it["pdf"])}">{html.escape(it["pdf"])}</a></td></tr>')
    parts.append('</table>')

    parts.append('<h2>CAN pages in the manual (per year)</h2>')
    parts.append('<div class="muted">The chart pages are the ones you want: the <b>Specification Chart</b> gives the bus ↔ module matrix; the <b>Signal Chart</b> says which ECU transmits each signal and which receive it; the <b>Communication Circuit</b> pages list main/branch lines with fault references. '
                 f'<span class="muted">(These open in the private library — sign in via the button top right.)</span></div>')
    open_year = "2026Z" if "2026Z" in years else (years[-1] if years else "")
    order = {"CAN": 0, "CAN FUNDAMENTAL": 1, "CAN GATEWAY": 2}
    for y in years:
        picks = [r for r in year_index(y) if r["l2"] == "LAN SYSTEM" and r["l3"] in order and r["title"] in CAN_PAGE_TITLES]
        if not picks:
            continue
        picks.sort(key=lambda r: (order.get(r["l3"], 9), CAN_PAGE_TITLES.index(r["title"]) if r["title"] in CAN_PAGE_TITLES else 99))
        parts.append(f'<details {"open" if y == open_year else ""}><summary>{short_year(y)} — {len(picks)} CAN pages</summary><ul class="pages">')
        for r in picks:
            parts.append(f'<li>[{esc(r["l3"])}] <a href="{page_link(base, y, r)}">{esc(r["title"])}</a><span class="id">{esc(r["sie_number"])}</span></li>')
        parts.append('</ul></details>')
    return page("CAN topology — Nissan Z", "".join(parts), active="/can", base=base, signed_in=signed_in, email=email)


# ---------------------------------------------------------------- TSBs
def tsbs_page(base=PRIV):
    rows = []
    p = os.path.join(ROOT, "tsbs", "INDEX.csv")
    if os.path.exists(p):
        rows = list(csv.DictReader(open(p, newline="")))
    parts = [f'<h1>Z TSBs, TechTalk &amp; campaigns ({len(rows)})</h1>',
             '<div class="muted">Nissan North America documents whose applicability includes the Z (2023+). docType: SB = service bulletin, TT = TechTalk, CP = campaign.</div>',
             '<table><tr><th>Type</th><th>Ref</th><th>Title</th><th>Z years</th><th>PDF</th></tr>']
    for r in rows:
        parts.append(f'<tr><td><span class="tag">{esc(r["docType"])}</span></td><td>{esc(r["ref"])}</td>'
                     f'<td><a href="{base}/tsbs/Z/{html.escape(r["file"])}">{esc(r["title"])}</a><div class="muted">{esc(r["section"])}</div></td>'
                     f'<td class="muted">{esc(r["z_years"])}</td><td><a href="{base}/tsbs/Z/{html.escape(r["file"])}">open</a></td></tr>')
    parts.append('</table>')
    return page("Z TSBs — Nissan Z docs", "".join(parts), active="/tsbs", base=base)


# ---------------------------------------------------------------- search
def do_search(q, base=PRIV, max_per_year=25):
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
            out.append({"year": y, "path": f"{base}/{y}/sie/{row['file']}", "title": esc(m.group(2)),
                        "ctx": esc(f"{m.group(1)} ({tid})"), "snippet": esc(snippet)})
            count += 1
            if count >= max_per_year:
                break
    return out


def search_page(q, results, base=PRIV):
    qh = esc(q)
    parts = [f'<h1>Search</h1><form class="search" action="{base}/search" method="get"><input type="search" name="q" value="{qh}" placeholder="Search all manuals…" autofocus><button>Search</button></form>'
             '<div class="muted">Full-text over 2023–2027. Results grouped by year; click to open the original ESM page.</div>']
    if q and not results:
        parts.append('<p>No matches.</p>')
    last_year = None
    for r in results:
        if r["year"] != last_year:
            parts.append(f'<h2>{short_year(r["year"])}</h2>')
            last_year = r["year"]
        parts.append(f'<div class="card"><a href="{r["path"]}"><b>{r["title"]}</b></a>'
                     f'<div class="muted">{r["ctx"]}</div>' + (f'<div class="snip">{r["snippet"]}</div>' if r["snippet"] else "") + '</div>')
    return page("Search — Nissan Z docs", "".join(parts), active="/search", base=base)


# ---------------------------------------------------------------- raw folder listing (private)
def listing_page(path, entries, base=PRIV):
    title = esc(path)
    parts = []
    for n in entries:
        isdir = os.path.isdir(os.path.join(ROOT, path.lstrip("/"), n))
        href = base + os.path.join(path, n).replace("//", "/") + ("/" if isdir else "")
        parts.append(f'<tr><td><a href="{html.escape(href)}">{html.escape(n)}{"/" if isdir else ""}</a></td></tr>')
    body = (f'<h1>Index of {title}</h1><div class="note">Raw ESM folder view. Names like <code>com.renault.intran.SIE104</code> are internal template folders — '
            f'use <a href="{base}/">Library home</a> → Browse by section, or <a href="/can-map">CAN map</a> / <a href="/can">CAN guide</a> for real section names.</div>'
            f'<p><a href="../">..</a></p><table>{"".join(parts)}</table>')
    return page(f"Index of {path}", body, base=base)


# ---------------------------------------------------------------- server
class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def log_message(self, format, *args):
        pass

    def _authed(self):
        return bool(self.headers.get("Cf-Access-Authenticated-User-Email")
                    or self.headers.get("Cf-Access-Jwt-Assertion"))

    def _access_email(self):
        return self.headers.get("Cf-Access-Authenticated-User-Email") or ""

    def _signed_in_hint(self):
        # public pages: Access cookie present => the visitor has a live Access session
        return self._authed() or ("CF_Authorization=" in (self.headers.get("Cookie") or ""))

    def _deny(self):
        self.send_response(403)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"403 - sign in via Cloudflare Access (the library is at /private/)\n")

    def _send(self, body, status=200, ctype="text/html; charset=utf-8"):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _can_map(self):
        cm = os.path.join(os.path.dirname(os.path.abspath(__file__)), "can_map.html")
        if os.path.exists(cm):
            return self._send(open(cm, encoding="utf-8").read())
        return self._send(page("not found", "<h1>can_map.html is missing</h1>"), 404)

    def _doc(self, name, base=""):
        title, path = PUBLIC_DOCS[name]
        if not os.path.exists(path):
            return self._send(page("not found", "<h1>Document missing</h1>", base=base), 404)
        body = f'<h1>{esc(title)}</h1><div class="muted">' + \
               (f'<a href="{base}/">Library</a> · ' if base else '') + \
               f'<a href="/">Home</a></div>' + md2html(open(path, encoding="utf-8").read())
        return self._send(page(title, body, base=base, signed_in=self._signed_in_hint() or base == PRIV))

    # ------------------------------------------------ public routing
    def _route_public(self, path, parsed):
        si = self._signed_in_hint()
        em = self._access_email()
        if path in ("/", "/index.html"):
            return self._send(public_home(signed_in=si, email=em))
        if path in ("/can-map", "/can-map/"):
            return self._can_map()
        if path == "/can":
            # public page, but its manual links must point into the private library
            return self._send(can_page(base=PRIV, signed_in=si, email=em))
        if path == "/robots.txt":
            return self._send("User-agent: *\nDisallow: /private\n", ctype="text/plain")
        for name in PUBLIC_DOCS:
            if path in (f"/{name}", f"/{name}.html"):
                return self._doc(name, base="")
            if path == f"/{name}.md":
                p = PUBLIC_DOCS[name][1]
                if os.path.exists(p):
                    return self._send(open(p, encoding="utf-8").read(), ctype="text/plain; charset=utf-8")
        return self._send(public_404(signed_in=si, email=em), 404)

    # ------------------------------------------------ private routing (rest = path without /private)
    def _route_private(self, rest, parsed):
        base = PRIV
        em = self._access_email()
        if rest in ("", "/"):
            return self._send(root_page(base=base, signed_in=True, email=em))
        if rest == "/search":
            q = urllib.parse.parse_qs(parsed.query).get("q", [""])[0].strip()
            return self._send(search_page(q, do_search(q, base), base=base) if q else search_page("", [], base=base))
        if rest == "/wiring" or rest.startswith("/wiring/"):
            y = rest.split("/wiring/")[1].strip("/") if rest.startswith("/wiring/") else None
            if y and y not in year_dirs():
                return self._send(page("not found", "<h1>No such year</h1>", base=base), 404)
            return self._send(wiring_page(y, base=base))
        if rest == "/can":
            return self._send(can_page(base=base, signed_in=True, email=em))
        if rest in ("/can-map", "/can-map/"):
            return self._can_map()
        if rest == "/tsbs":
            return self._send(tsbs_page(base=base))
        if rest.startswith("/browse/"):
            y = rest.split("/browse/")[1].strip("/")
            if y not in year_dirs():
                return self._send(page("not found", "<h1>No such year</h1>", base=base), 404)
            return self._send(browse_page(y, base=base))
        for name in PUBLIC_DOCS:
            if rest in (f"/{name}", f"/{name}.html"):
                return self._doc(name, base=base)
        fs = os.path.join(ROOT, rest.lstrip("/"))
        if os.path.isdir(fs):
            names = sorted(os.listdir(fs))
            return self._send(listing_page(rest if rest.endswith("/") else rest + "/", names, base=base))
        # static file from ROOT under the /private prefix
        self.path = rest
        return super().do_GET()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if path == PRIV or path.startswith(PRIV + "/"):
            if not self._authed():
                return self._deny()
            rest = path[len(PRIV):] or "/"
            return self._route_private(rest, parsed)
        return self._route_public(path, parsed)

    def do_HEAD(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if path == PRIV or path.startswith(PRIV + "/"):
            if not self._authed():
                return self._deny()
            self.path = path[len(PRIV):] or "/"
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
