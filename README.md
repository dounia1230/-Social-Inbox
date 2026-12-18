# Social Inbox

Unified inbox for emails and social messages: ML triage (spam, importance, category),
AI-drafted replies, **mandatory human validation before any send**, dashboard and MLOps chain.

See `CLAUDE.md` and `docs/` for scope and API contract.

## Run locally (phase 1)

```bash
cp .env.example .env          # then change the secrets
docker compose up --build
```

| Service      | URL                                  |
|--------------|--------------------------------------|
| api-gateway  | http://localhost:8000/docs           |
| health       | http://localhost:8000/health         |
| metrics      | http://localhost:8000/metrics        |
| MinIO console| http://localhost:9001                |

Demo accounts (from `.env`): `admin@social-inbox.local / admin123`, `agent@social-inbox.local / agent123`.

```bash
curl -X POST localhost:8000/api/v1/auth/login -H "Content-Type: application/json" \
  -d '{"email":"admin@social-inbox.local","password":"admin123"}'
curl localhost:8000/api/v1/auth/me -H "Authorization: Bearer <accessToken>"
```

## Tests

```bash
poetry install --with dev --no-root
poetry run pytest -q
poetry run ruff check .
```
