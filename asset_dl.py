#!/usr/bin/env python3
"""Second pass: download assets (illustration gifs, css, js, images) referenced by ESM pages.
usage: asset_dl.py <session> <outdir>
"""
import sys, os, re, json, urllib.request, urllib.error, posixpath
from concurrent.futures import ThreadPoolExecutor, as_completed
from crawl import BASE, UA, ckheader

def main():
    session, outdir, subpath = sys.argv[1], sys.argv[2], sys.argv[3]
    SPREFIX = f"/api/unity/legacy-content/session/{session}/{subpath}/"
    sie = os.path.join(outdir, 'sie')
    refs = {}
    for root, _, files in os.walk(sie):
        for fn in files:
            if not fn.lower().endswith(('.html', '.htm')): continue
            p = os.path.join(root, fn)
            try: t = open(p, 'rb').read().decode('utf-8', 'ignore')
            except Exception: continue
            for m in re.finditer(r'(?:src|href)\s*=\s*"([^"]+)"', t):
                u = m.group(1).strip()
                if not u or u.startswith(('http', '#', 'mailto', 'javascript', 'data:')): continue
                u = u.split('#')[0].split('?')[0]
                if not u: continue
                # page rel path under S: sie/...
                rel = os.path.relpath(p, sie)
                resolved = posixpath.normpath(posixpath.join(posixpath.dirname(rel), u))
                if resolved.startswith('..') or resolved.startswith('/'): continue
                refs.setdefault(resolved, None)
    print('unique refs', len(refs), flush=True)
    todo = [r for r in refs if not (os.path.exists(os.path.join(sie, r)) and os.path.getsize(os.path.join(sie, r)) > 100)]
    print('todo', len(todo), flush=True)
    fails = []
    def dl(rel):
        dst = os.path.join(sie, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        # path under S: need the session base includes refgh0v/... prefix of the manual
        url = SPREFIX + rel
        req = urllib.request.Request(BASE + url, headers={"User-Agent": UA, "Cookie": ckheader(url), "Referer": BASE + "/"})
        with urllib.request.urlopen(req, timeout=40) as r:
            b = r.read()
        if b'<title>\r\n\tError' in b[:400] or b'class="Error"' in b[:600]:
            raise RuntimeError('errorpage')
        with open(dst, 'wb') as f: f.write(b)
        return len(b)
    n = 0; tot = 0
    with ThreadPoolExecutor(max_workers=int(os.environ.get('ASSET_WORKERS','16'))) as ex:
        futs = {ex.submit(dl, r): r for r in todo}
        for fu in as_completed(futs):
            n += 1
            try: tot += fu.result()
            except Exception as e: fails.append((futs[fu], str(e)[:120]))
            if n % 500 == 0: print('assets', n, '/', len(todo), 'fail', len(fails), flush=True)
    json.dump(fails, open(os.path.join(outdir, '_asset_failures.json'), 'w'), indent=1)
    print('DONE assets', n, 'bytes', tot, 'fails', len(fails), fails[:10], flush=True)

if __name__ == '__main__':
    main()
