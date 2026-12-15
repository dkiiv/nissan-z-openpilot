import json, os, sys, time, urllib.request, urllib.parse, re
SEC='.secrets/techinfo_cookies.json'
cks=json.load(open(SEC))
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
BASE="https://www.nissan-techinfo.com"
def ckheader(path):
    return '; '.join(f"{c['name']}={c['value']}" for c in cks if path.startswith(c['path']))
def get(path, raw=False):
    if path.startswith('http'):
        path=path[len(BASE):]
    req=urllib.request.Request(BASE+path, headers={"User-Agent":UA,"Cookie":ckheader(path),"Referer":BASE+"/"})
    r=urllib.request.urlopen(req, timeout=40)
    b=r.read()
    return b if raw else b.decode('utf-8','ignore')
if __name__=='__main__':
    out=get(sys.argv[1])
    print(out[:int(sys.argv[2]) if len(sys.argv)>2 else 3000])
