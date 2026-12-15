#!/usr/bin/env python3
"""Bulk-download a Nissan TechInfo ESM publication given its session path.
usage: download_esm.py <session> <sm|wd> <year> <Z> <PUBID> <outdir>
"""
import sys, os, json, re, threading, time, urllib.request, urllib.error, xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = "https://www.nissan-techinfo.com"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
CKS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.secrets/techinfo_cookies.json')))

def cookie_for(path):
    return '; '.join(f"{c['name']}={c['value']}" for c in CKS if path.startswith(c['path']))

def get(path, retries=3):
    for i in range(retries):
        try:
            req = urllib.request.Request(BASE + path, headers={"User-Agent": UA, "Cookie": cookie_for(path), "Referer": BASE + "/"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read()
        except Exception as e:
            if i == retries - 1:
                raise
            time.sleep(1 + i)

def main():
    session, kind, year, model, pubid, outdir = sys.argv[1:7]
    S = f"/api/unity/legacy-content/session/{session}/refgh0v/{kind}/{year}/{model}/{pubid}"
    os.makedirs(outdir, exist_ok=True)
    idx = os.path.join(outdir, 'allsie.xml')
    if os.path.exists(idx) and os.path.getsize(idx) > 1000:
        xml = open(idx, 'rb').read()
    else:
        xml = get(S + '/data/allsie.xml'); open(idx, 'wb').write(xml)
    root = ET.fromstring(xml.lstrip(b'\xef\xbb\xbf'))
    rows = root.findall('row')
    files = sorted({r.get('SIE_FILEPATH')[2:] for r in rows if r.get('SIE_FILEPATH')})
    print('rows', len(rows), 'files', len(files), flush=True)
    log = open(os.path.join(outdir, '_download.log'), 'w')
    fail = []
    def dl(rel):
        dst = os.path.join(outdir, 'sie', rel)
        if os.path.exists(dst) and os.path.getsize(dst) > 300:
            return ok_skip(dst)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        b = get(S + '/' + rel)
        if b'class="Error"' in b[:600] or b'<title>\r\n\tError' in b[:600]:
            raise RuntimeError('error page')
        with open(dst, 'wb') as f: f.write(b)
        return dst
    done = 0
    def ok_skip(p): return p
    with ThreadPoolExecutor(max_workers=int(os.environ.get('DL_WORKERS','16'))) as ex:
        futs = {ex.submit(dl, r): r for r in files}
        for fu in as_completed(futs):
            done += 1
            try: fu.result()
            except Exception as e: fail.append((futs[fu], str(e)[:100]))
            if done % 250 == 0: print('progress', done, '/', len(files), 'fail', len(fail), flush=True); log.write(f'{done}/{len(files)}\n'); log.flush()
    # asset refs (css/js/img) inside downloaded pages — collect and download
    assets = set()
    for r in files:
        p = os.path.join(outdir, 'sie', r)
        try: t = open(p, 'rb').read().decode('utf-8', 'ignore')
        except Exception: continue
        for m in re.finditer(r'(?:src|href)="([^"]+)"', t):
            u = m.group(1).strip()
            if not u or u.startswith(('http', '#', 'mailto', 'javascript')): continue
            # resolve relative to S root (pages reference ../css etc. from sie/rel depth unknown) — try as-is relative to docs
            assets.add(u)
    print('asset refs', len(assets), flush=True)
    # common assets referenced from root-relative paths like ../css/ph_sie.css (relative to <manual>/a/b/.. = manual root)
    common = sorted({a.split('/')[-1] for a in assets if a.startswith('../')})
    # download main shared dirs
    shared = ['css/ph_sie.css','scripts/ph_sie_logic.js','scripts/ph_popupmenu.js','scripts/ph_config.js','scripts/ph_msxml.js','scripts/ph_combination.js']
    for s in shared:
        try:
            dst = os.path.join(outdir, s); os.makedirs(os.path.dirname(dst), exist_ok=True)
            if not os.path.exists(dst): open(dst,'wb').write(get(S + '/' + s))
        except Exception as e: fail.append((s, str(e)[:100]))
    json.dump({'files': len(files), 'failed': fail}, open(os.path.join(outdir, '_failures.json'), 'w'), indent=1)
    print('FAILED', len(fail), fail[:20], flush=True)

if __name__ == '__main__':
    main()
