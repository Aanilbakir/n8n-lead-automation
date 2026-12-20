# n8n Lead Automation

A contact form sends a lead to **n8n**. A small **FastAPI** service scores the lead and drafts a reply with AI, the lead is saved to a Postgres table, and the reply is emailed to the lead **only after a person approves it** from an approval email.

Runs locally and for free: deterministic rule-based scoring by default, a local model through Ollama if you want real AI, and Claude or OpenAI if you bring a key. All email is captured by Mailpit, so nothing leaves your machine.

![Screenshot of the n8n workflow](docs/screenshot.png)

> The workflow in the n8n 3.6.8 editor after `docker compose up`. Replace `docs/screenshot.png` with your own capture if you change the flow.

## What happens to a lead

1. **Form** (`http://localhost:8000`): the FastAPI service validates the fields and forwards the lead to the n8n webhook with a shared secret header.
2. **Config**: a Set node holds the operator address, sender address and approval page URL (filled from `.env` at setup).
3. **Score lead with AI**: n8n calls `POST /score` (API key protected). The service returns a 0-100 score, a tier (`hot` ≥ 70, `warm` ≥ 40, `cold`), short reasons and a draft reply.
4. **Save lead**: n8n inserts the lead into the `leads` table with status `awaiting_approval` and a random approval token.
5. **Ask operator for approval**: n8n emails the operator the lead, the score and the draft, with *Approve* and *Reject* links.
6. **Wait for approval**: the execution pauses for up to 48 hours. A link in the email only opens a confirmation page (`GET /approve` on the FastAPI service). The decision is made by the button on that page, which POSTs to n8n's signed resume URL. Mail scanners that prefetch links therefore cannot approve or reject anything.
7. The POST must carry the lead's token. Valid + approve → **send the reply** and mark `replied`. Valid + reject → mark `rejected`. Wrong token or timeout → mark `approval_invalid`; no email is sent.

## Architecture

```mermaid
flowchart LR
    F[Contact form<br/>FastAPI :8000] -->|POST + X-Webhook-Secret| W[n8n Webhook]
    subgraph n8n workflow
      W --> C[Config] --> S[Score lead with AI]
      S --> D[Save lead]
      D --> A[Ask operator<br/>for approval]
      A --> WT[Wait for approval]
      WT --> V{Valid token?}
      V -- yes --> AP{Approved?}
      V -- no / timeout --> MI[Mark invalid]
      AP -- yes --> R[Send reply to lead] --> MR[Mark replied]
      AP -- no --> MJ[Mark rejected]
    end
    S -->|POST /score + X-API-Key| API[Scoring API<br/>rules · Ollama · Claude · OpenAI]
    D & MR & MJ & MI --> PG[(Postgres<br/>leads table)]
    A & R --> M[Mailpit SMTP<br/>:8025 inbox]
    M -. operator opens link .-> P[Confirmation page<br/>FastAPI /approve]
    P -. button: POST decision + token .-> WT
```

```
scoring-api/           FastAPI service: /score, /health, demo form, /approve page; tests
workflows/             n8n workflow export (lead-automation.json)
n8n/                   one-shot setup: builds credentials and Config values from .env, imports + publishes the workflow
db/init.sql            leads table
docker-compose.yml     Postgres, Mailpit, scoring API, n8n (+ optional Ollama)
```

## Quick start

Requirements: Docker with Compose.

```bash
cp .env.example .env
# replace every change-me value, e.g. with: openssl rand -hex 24
docker compose up --build
```

| Service | URL |
| --- | --- |
| Contact form | http://localhost:8000 |
| n8n editor | http://localhost:5678 (create the owner account on first visit) |
| Mailpit inbox | http://localhost:8025 |
| Leads table | `postgresql://leads:<password>@localhost:54323/leads` |

Then submit the form, open the approval email in Mailpit, follow **Approve and send**, confirm on the page that opens, and the reply appears in Mailpit too.

On first start the `n8n-setup` container starts n8n once (n8n 3.x creates its data encryption key on first start), imports the credentials (built from `.env`, encrypted by n8n with `N8N_ENCRYPTION_KEY`) and the workflow, and publishes it. Later starts skip the import so your edits in the editor are kept. Run `N8N_FORCE_REIMPORT=true docker compose up` to import again. You also need this after changing `SCORING_API_KEY`, `N8N_WEBHOOK_SECRET`, the DB password or the addresses in `.env`: n8n keeps the values from the last import, so calls would otherwise fail with 401/403. Reimporting replaces your edits to the workflow.

### Scoring providers

| `LLM_PROVIDER` | Cost | Notes |
| --- | --- | --- |
| `rules` (default) | free | Budget, business email domain, role seniority, buying-intent words, spam signals. Deterministic. |
| `ollama` | free | `docker compose --profile ollama up --build`; pulls `llama3.2:3b` on first start. JSON output is constrained with a schema. |
| `anthropic` | paid | Needs `ANTHROPIC_API_KEY`. Uses structured JSON output, and the server-side refusal fallback on models that support it. |
| `openai` | paid | Needs `OPENAI_API_KEY`. |

If a model call fails or returns unusable output, the service falls back to the rules and reports `provider: "rules (fallback from …)"`, so a model outage does not stop leads and the fallback stays visible in the table.

Infrastructure failures are different. The form confirms as soon as n8n accepts the lead. If the scoring API, the database or SMTP is down after that, the execution fails and the lead is only in n8n's failed executions (**Executions** tab), where you can retry it. If sending the approved reply fails, the row stays `awaiting_approval`. Add an n8n error workflow for alerting in real use.

## Development

```bash
cd scoring-api
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run uvicorn app.main:app --reload   # needs SCORING_API_KEY in the environment or .env
```

Tests cover the rule scorer, model-output parsing and fallback, the HTTP API (auth, validation, form forwarding, the approval page) and static checks on the workflow export: connections, expressions that reference other nodes, the approval gate before the lead email, POST-only resume, parameterised SQL, no `$env` access, and that every credential the workflow uses is provisioned from `.env`.

The full flow was also tested end to end against n8n 3.6.8. Approve sends the reply. A simulated link-scanner GET changes nothing. Reject, a forged token and a foreign resume URL are all refused.

CI (GitHub Actions) runs lint, format check and tests, validates the compose file, builds the API image and scans the git history for secrets.

## Security notes

- `.env` is git-ignored and checked in CI. The workflow export references credentials by id only; their values are created from `.env` at setup time.
- The webhook needs `X-Webhook-Secret`, `/score` needs `X-API-Key` (constant-time comparison).
- Lead fields are treated as untrusted input in the model prompt. The reply recipient is the lead's validated email, not model output.
- SQL in n8n uses query parameters, never string interpolation.
- Opening an approval link only shows a confirmation page; the decision needs a POST from its button. The page is served with `Referrer-Policy: no-referrer` and `Cache-Control: no-store`, and only posts to resume URLs under `N8N_PUBLIC_URL`.
- The POST must carry a per-lead random token from the database. A request with the signed resume URL but without the token can only mark the lead `approval_invalid`, never send mail.
- Workflow expressions don't read environment variables (`N8N_BLOCK_ENV_ACCESS_IN_NODE` keeps its secure default). Settings live in the Config node.
- Ports bind to `127.0.0.1`. **This is a demo:** put n8n behind HTTPS and real authentication before exposing it.

## License

MIT
