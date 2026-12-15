# Web front end — z.4xavior.com (Nissan Z ESM docs viewer)

`esm_server.py` — stdlib-only Python HTTP server that serves `docs/esm/` plus human-navigable pages
(`/` landing, `/browse/<year>`, `/wiring[/<year>]`, `/can`, `/tsbs`, `/search?q=`). Binds
`127.0.0.1:8787` and answers 403 unless the request carries the Cloudflare Access identity header
(`Cf-Access-Authenticated-User-Email` or `Cf-Access-Jwt-Assertion`).

`build_meta.py` — builds `meta/wd.json` (section ↔ wiring-diagram PDF map) by scanning the ESM pages; run
after the archive changes. `meta/wd.json` is committed so the server works without re-scanning.

`systemd/esm-docs.service` — user unit that runs the server.
`systemd/cloudflared-zdocs.service` — user unit for the `zdocs` Cloudflare Tunnel (ingress
`z.4xavior.com` → `http://127.0.0.1:8787`, remote-managed; token file
`~/.hermes/secrets/cf-tunnel-zdocs.token` — NOT in git).

## Deploy / restore from the backup tarball

```bash
# 1. unpack the project tarball so ~/projects/nissan-z-openpilot contains docs/esm + web/
cd /home/user/projects/nissan-z-openpilot
python3 web/build_meta.py                        # only if meta/wd.json is missing
cp web/systemd/esm-docs.service web/systemd/cloudflared-zdocs.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now esm-docs.service cloudflared-zdocs.service
# 2. cloudflared binary + tunnel token + DNS/Access app:
#    - cloudflared at ~/.local/bin/cloudflared
#    - token: Cloudflare API -> GET /accounts/<acct>/cfd_tunnel/<id>/token (tunnel 'zdocs',
#      e20c818b-35c8-44f8-845c-b7b626efc6a7) -> ~/.hermes/secrets/cf-tunnel-zdocs.token (chmod 600)
#    - DNS: proxied CNAME z -> e20c818b-....cfargotunnel.com
#    - Access app 'nissan-z-docs' (aud 7340eeac…): Google only, auto_redirect_to_identity,
#      reusable loginPolicy, 24h. See homelab docs/nissan-z-esm-docs.md.
# 3. check
curl -s -o /dev/null -w '%{http_code}\n' -H 'Cf-Access-Authenticated-User-Email: x' http://127.0.0.1:8787/   # 200
curl -sI https://z.4xavior.com/ | head -3       # 302 -> cloudflareaccess.com
```
