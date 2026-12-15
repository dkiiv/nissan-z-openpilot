#!/usr/bin/env python3
"""Tiny static file server + search for the Nissan Z ESM archive.

Bind: 127.0.0.1:8787 (public access only via Cloudflare Tunnel + Access).
Origin guard: requires the Cf-Access-Authenticated-User-Email header (set by Cloudflare Access).
"""
import csv
import html
import os
import re
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = "/home/user/projects/nissan-z-openpilot/docs/esm"
BIND = ("127.0.0.1", 8787)

_index_cache = {}
_search_cache = {}


def year_index(year):
    """Load INDEX.csv rows for a year -> list of dicts."""
    if year in _index_cache:
        return _index_cache[year]
    rows = []
    p = os.path.join(ROOT, year, "INDEX.csv")
    if os.path.exists(p):
        with open(p, newline="") as f:
            rows = list(csv.DictReader(f))
    _index_cache[year] = rows
    return rows


def year_dirs():
    return sorted(d for d in os.listdir(ROOT) if d.endswith("Z") and os.path.isdir(os.path.join(ROOT, d)))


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
            out.append({
                "year": y, "path": f"/{y}/sie/{row['file']}", "title": html.escape(m.group(2)),
                "ctx": html.escape(f"{m.group(1)} ({tid})"), "snippet": html.escape(snippet),
            })
            count += 1
            if count >= max_per_year:
                break
    return out


PAGE_HEAD = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Nissan Z (RZ34) docs</title>
<style>
 body{font:15px/1.45 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#111}
 h1{font-size:22px;margin:0 0 4px} a{color:#0b57d0;text-decoration:none} a:hover{text-decoration:underline}
 form{display:flex;gap:8px;margin:14px 0 22px} input[type=search]{flex:1;padding:9px 12px;font-size:15px;border:1px solid #bbb;border-radius:8px}
 button{padding:9px 16px;border:1px solid #0b57d0;background:#0b57d0;color:#fff;border-radius:8px;font-size:15px}
 .muted{color:#666;font-size:13px} .card{border:1px solid #ddd;border-radius:10px;padding:10px 14px;margin:8px 0}
 .snip{color:#333;font-size:13px;background:#f6f8fa;padding:6px 8px;border-radius:6px;margin-top:4px;white-space:pre-wrap}
 table{border-collapse:collapse} td{padding:2px 10px 2px 0;vertical-align:top}
 code{background:#f3f4f6;padding:1px 5px;border-radius:4px;font-size:13px}
</style></head><body>
<h1>Nissan Z (RZ34) — TechInfo archive</h1>
<div class="muted">Nissan service manuals 2023–2026, Z TSBs, wiring diagrams. Local-only copies; Access-gated.</div>
<form action="/search" method="get"><input type="search" name="q" placeholder="Search all manuals: turbocharger, spark plug, EPS, CAN, DTC C1602…" autofocus><button>Search</button></form>
"""


def root_page():
    rows = []
    for y in year_dirs():
        rows.append(f'<tr><td><a href="/{y}/">{y}</a></td><td class="muted">{len(year_index(y))} sections</td></tr>')
    extra = ["FINDINGS.md", "README.md", "INDEX_ALL_YEARS.csv", "tsbs/", "z_tsbs.json"]
    ex = " · ".join(f'<a href="/{html.escape(e)}{("/" if e.endswith("/") else "")}">{html.escape(e)}</a>' for e in extra)
    return (PAGE_HEAD + "<h2 style='font-size:16px'>Manuals</h2><table>" + "".join(rows) + "</table>"
            + f"<p class='muted'>{ex}</p></body></html>")


def search_page(q, results):
    qh = html.escape(q)
    parts = [PAGE_HEAD, f"<h2 style='font-size:16px'>Results for “{qh}”</h2>"]
    if not results:
        parts.append("<p>No matches.</p>")
    last_year = None
    for r in results:
        if r["year"] != last_year:
            parts.append(f"<h3 style='font-size:15px;margin:18px 0 4px'>{r['year']}</h3>")
            last_year = r["year"]
        parts.append(
            f'<div class="card"><a href="{r["path"]}"><b>{r["title"]}</b></a>'
            f'<div class="muted">{r["ctx"]}</div>'
            + (f'<div class="snip">{r["snippet"]}</div>' if r["snippet"] else "") + "</div>")
    parts.append("</body></html>")
    return "".join(parts)


def listing_page(path, entries):
    title = html.escape(path)
    parts = []
    for n in entries:
        isdir = os.path.isdir(os.path.join(ROOT, path.lstrip("/"), n))
        href = os.path.join(path, n).replace("//", "/") + ("/" if isdir else "")
        parts.append(f'<tr><td><a href="{html.escape(href)}">{html.escape(n)}{"/" if isdir else ""}</a></td></tr>')
    rows = "".join(parts)
    return f"<!doctype html><html><head><meta charset='utf-8'><title>Index of {title}</title>" \
           f"<style>body{{font:14px/1.5 -apple-system,Segoe UI,Arial,sans-serif;max-width:1000px;margin:20px auto;padding:0 16px}}" \
           f"td{{padding:1px 8px 1px 0}} a{{color:#0b57d0;text-decoration:none}}</style></head><body>" \
           f"<h2 style='font-size:16px'>Index of {title}</h2><p><a href='/'>← home</a> · <a href='../'>..</a></p><table>{rows}</table></body></html>"


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def log_message(self, fmt, *args):
        pass  # ramble-free logs

    def _authed(self):
        return bool(self.headers.get("Cf-Access-Authenticated-User-Email")
                    or self.headers.get("Cf-Access-Jwt-Assertion"))

    def _deny(self):
        self.send_response(403)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"403 - via Cloudflare Access only\n")

    def do_GET(self):
        if not self._authed():
            return self._deny()
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if path == "/search":
            q = urllib.parse.parse_qs(parsed.query).get("q", [""])[0].strip()
            body = search_page(q, do_search(q)) if q else PAGE_HEAD + "</body></html>"
            data = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path in ("/", "/index.html") and not os.path.exists(os.path.join(ROOT, "index.html")):
            data = root_page().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        fs = os.path.join(ROOT, path.lstrip("/"))
        if os.path.isdir(fs):
            names = sorted(os.listdir(fs))
            data = listing_page(path if path.endswith("/") else path + "/", names).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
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
