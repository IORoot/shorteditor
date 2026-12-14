## Git

Branch from `origin/master` after `git fetch`. The local `master` can lag behind it and give stale code.

## Agent skills

### Issue tracker

Specs live in `docs/superpowers/specs/`. Issues are local markdown files in `.scratch/<feature-slug>/`, one folder per feature. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

### Deploying to the NAS

To change the running NAS container, use `ssh ugreen`. The compose project is `/volume1/docker/shorteditor`. Update with `docker compose pull && docker compose up -d` there. Nginx Proxy Manager runs on the NAS: its database is `/volume1/docker/nginx-proxy-manager/data/database.sqlite`, and each host's nginx config is `data/nginx/proxy_host/<id>.conf`. After changing a config, run `docker exec nginx-proxy-manager nginx -t` then `nginx -s reload`. Full steps: `docs/nas-docker-setup.md`.
