#!/usr/bin/env python3
"""Build metadata for the ESM web viewer: which section owns which wiring-diagram PDF.

Writes web/meta/wd.json:
  {"2023Z": [{"l1","l2","l3","title","sie_number","file","pdf"}, ...], ...}
"""
import csv
import json
import os
import re

ROOT = "/home/user/projects/nissan-z-openpilot/docs/esm"
OUT = "/home/user/projects/nissan-z-openpilot/web/meta/wd.json"

WD_RE = re.compile(r'href="[^"]*WD_pdf/([^"]+\.pdf)"')


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out = {}
    for d in sorted(x for x in os.listdir(ROOT) if x.endswith("Z") and os.path.isdir(os.path.join(ROOT, x))):
        idx = os.path.join(ROOT, d, "INDEX.csv")
        if not os.path.exists(idx):
            continue
        rows = list(csv.DictReader(open(idx, newline="")))
        items = []
        for r in rows:
            p = os.path.join(ROOT, d, "sie", r["file"])
            if not os.path.exists(p):
                continue
            t = open(p, "rb").read().decode("utf-8", "ignore")
            for pdf in set(WD_RE.findall(t)):
                items.append({"l1": r["l1"], "l2": r["l2"], "l3": r["l3"], "title": r["title"],
                              "sie_number": r["sie_number"], "file": r["file"], "pdf": pdf})
        items.sort(key=lambda x: (x["l1"], x["l2"], x["l3"], x["title"]))
        out[d] = items
        print(d, len(items), "wiring-diagram refs,", len({i['pdf'] for i in items}), "unique PDFs")
    json.dump(out, open(OUT, "w"), indent=1)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
