# Web front end — z.4xavior.com (Nissan Z RZ34 docs; public + private split)

`esm_server.py` — stdlib-only Python HTTP server. Binds `127.0.0.1:8787` (only the cloudflared
tunnel reaches it). Two sections:

- **Public (no auth):** `/` (project home, "Sign in" button) · `/can-map` (interactive CAN map) ·
  `/can` (CAN topology guide) · `/findings` `/harness` `/port` `/bench` (markdown docs rendered) ·
  `/robots.txt` (disallow /private). Any other public path → 404 (no ESM files leak).
- **Private (`/private/...`, Cloudflare Access → Google):** library home (`/private/`), section tree
  (`/private/browse/<year>`), wiring-diagram index (`/private/wiring[/<year>]`), TSBs
  (`/private/tsbs`), full-text search (`/private/search?q=`), and the raw ESM archive at
  `/private/<year>Z/sie/...`. Origin enforces the Access identity header
  (`Cf-Access-Authenticated-User-Email` or `Cf-Access-Jwt-Assertion`) on every `/private` request → 403
  otherwise (defence in depth; Cloudflare Access normally answers 302 first).
  Public pages detect a live Access session by the `CF_Authorization` cookie (shows "Library →" /
  "Sign out" instead of "Sign in").

`build_meta.py` — builds `meta/wd.json` (section ↔ wiring-diagram PDF map) by scanning the ESM pages; run
after the archive changes. `meta/wd.json` is committed so the server works without re-scanning.
`can_map.html` — the standalone interactive CAN topology page served at `/can-map` (and `/private/can-map`).

`systemd/esm-docs.service` — user unit that runs the server (system python3).
`systemd/cloudflared-zdocs.service` — user unit for the `zdocs` Cloudflare Tunnel (ingress
`z.4xavior.com` → `http://127.0.0.1:8787`, remote-managed; token file
`~/.hermes/secrets/cf-tunnel-zdocs.token` — NOT in git).

## Cloudflare Access app
One app: **`nissan-z-docs`** (id `789d06f3…`, aud `7340eeac…`) — now **path-scoped**:
domain/destination `z.4xavior.com/private`, Google IdP only, auto_redirect_to_identity, reusable
`loginPolicy`, 24h. Everything outside `/private` is unprotected by Access; the public/private split is
enforced by the server (whitelist of public routes + header guard on /private).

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
#    - Access app 'nissan-z-docs' (aud 7340eeac…): domain z.4xavior.com/private, Google only,
#      auto_redirect_to_identity, reusable loginPolicy, 24h. See homelab docs/nissan-z-esm-docs.md.
# 3. check
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8787/                        # 200 public
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8787/private/               # 403 no header
curl -s -o /dev/null -w '%{http_code}\n' -H 'Cf-Access-Authenticated-User-Email: x' http://127.0.0.1:8787/private/  # 200
curl -sI https://z.4xavior.com/ | head -1        # 200 (public)
curl -sI https://z.4xavior.com/private/ | head -1 # 302 -> cloudflareaccess.com
```
