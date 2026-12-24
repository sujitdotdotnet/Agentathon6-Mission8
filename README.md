# Mission 8: Evals and Observability

**The question this mission answers: how do you know your agent works?**

In Missions 1 to 7 you built agents that worked on the day you built them. Today you learn the basic
process teams use to *prove* that an agent works, and to *look inside* a run when it does not.
This is the light version. The full version (datasets at scale, dashboards, automation) is the
Evals Workshop for Diamond members.

| Word | Meaning in one line |
| --- | --- |
| Eval | A test for an AI agent: fixed questions, an answer key, and a score. |
| Golden dataset | The question paper and the answer key. The agent is the student; the eval is the examiner. |
| Rule-based check | An exact yes/no check in plain Python. Free and repeatable. Always start here. |
| Synthetic dataset | Test questions drafted by a model, then verified by a person. |
| LLM judge | A second model that marks the meaning of a reply against a written rubric. |
| Metric | A score you track: pass rate, judge score, or a ready-made DeepEval metric. |
| Regression | Something that passed before a change and fails after it. |
| Trace | The list of steps one run took: model calls, tools, arguments, tokens, time. |
| Observability | Being able to look inside a run after it has happened. |

## The agent we test

An expense claims assistant (`claims_agent.py`), shown as a Streamlit app. It reads a small claims
register and may approve a claim by itself only if it is **5000 rupees or less** and follows the
policy. Anything larger goes to the manager.

## Live deployments

| Surface | URL | Purpose |
| --- | --- | --- |
| Streamlit UI | https://sujitpatel-agentathon6-mission8.streamlit.app/ | Interactive multipage hub (Home + Labs 01–08) for browsers |
| Vercel REST API | https://agentathon6-mission8.vercel.app/ | Stateless JSON `POST` API (`/agent`, `/chat`, `/judge`, `/health`, `/api/*`) for SecAgents / Promptfoo |

*(Streamlit Community Cloud redirects stateless `POST` requests to its auth proxy, so UI and REST API are split cleanly across Streamlit Cloud and Vercel.)*

## Set up (five minutes)

1. Install `uv` if you do not have it. Python 3.11 or newer is needed.
2. In this folder run `uv sync` (`deepeval>=3.0` is now included in default dependencies in `pyproject.toml`, so no extra flag is needed).
3. Copy `.env.example` to `.env` and paste your API key(s).
4. Run `uv run 00_setup_check.py`. It must say **ALL GOOD**.

### Supported LLM providers & automatic fallback

`models.py` supports 5 providers using already-installed LangChain packages:

| Order | Provider | Env var | Default model |
| --- | --- | --- | --- |
| 1 (default) | DeepSeek | `DEEPSEEK_API_KEY` | `deepseek-chat` |
| 2 | OpenRouter | `OPENROUTER_API_KEY` | `openrouter/free` |
| 3 | Groq | `GROQ_API_KEY` | `openai/gpt-oss-120b` |
| 4 | OpenAI | `OPENAI_API_KEY` | `gpt-4o-mini` |
| 5 | Google Gemini | `GEMINI_API_KEY` | `gemini-2.5-flash` |

- **Automatic ordered fallback:** When a provider fails with a provider-level error (`401`, `402`, `403`, `429`, `5xx`, auth, billing, rate-limit, quota, or timeout), `models.py`, `claims_agent.py`, and `evals_common.py` automatically try the next configured server key in order: `DeepSeek → OpenRouter → Groq → OpenAI → Google Gemini`.
- **Groq free plan:** Allows 100 requests/day. When Groq hits its daily limit and a DeepSeek key is configured, the app switches to DeepSeek and records a marker (`results/.groq_daily_limit` locally, or `/tmp/.mission8_groq_daily_limit` on Vercel).
- **Per-session sidebar override:** In the Streamlit app, the left sidebar (`app_pages/sidebar.py`) lets each user pick a provider and optionally paste their own API key (`persist_state="session"`, stored strictly in `st.session_state` — never written to `os.environ`). Saved runs in `results/` are reused to save quota.
- **Model overrides:** Optionally override defaults via `DEEPSEEK_MODEL`, `OPENROUTER_MODEL`, `GROQ_MODEL`, `OPENAI_MODEL`, or `GEMINI_MODEL` in `.env` (see `.env.example`).

## The eight steps, in order

| Step | File | What you learn |
| --- | --- | --- |
| 0 | `00_setup_check.py` | Your machine is ready |
| 1 | `01_agent_under_test_app.py` | The agent as a Streamlit app. It looks fine. What have we not tested? |
| 2 | `02_manual_testing_problem.py` | Same question, different words each time. An exact-match test fails correct answers. |
| 3 | `03_golden_dataset_and_rule_checks.py` | The golden dataset, rule-based checks, and the first metric: pass rate |
| 4 | `04_synthetic_golden_dataset.py` | A model drafts test questions, you give the answer key, you run your own cases |
| 5 | `05_llm_as_judge.py` | A rubric, an LLM judge, its cost, and testing the judge itself |
| 6 | `06_ready_made_metrics_deepeval.py` | The same judge with DeepEval, the library used in industry |
| 7 | `07_regression_and_tracing.py` | Look inside a run (trace), change one sentence of the prompt, watch the metrics fall, find the cause, fix, run again |
| 8 | `08_capstone_evaluation_app.py` | A Streamlit app that brings it together |

Steps 1 to 8 are Streamlit apps. Open **all of them together** from the multipage hub (with sidebar navigation, Home cards, and the shared LLM provider sidebar):

```powershell
uv run streamlit run streamlit_app.py
```

Each lab still runs standalone with `uv run streamlit run <file>`. Only the setup check (`uv run 00_setup_check.py`) runs in the terminal.

## Capstone: put the app on Streamlit Community Cloud (free)

1. Put this folder in a GitHub repository. `.gitignore` keeps `.env` out; check that it is not there.
2. Go to https://share.streamlit.io, choose **Create app**, pick the repository and `streamlit_app.py` (all labs 01–08) or `08_capstone_evaluation_app.py` (capstone only).
3. Under **Advanced settings → Secrets**, paste:

```toml
DEEPSEEK_API_KEY = "your_deepseek_key"
OPENROUTER_API_KEY = "your_openrouter_key"   # optional backup
GROQ_API_KEY = "your_groq_key"               # optional backup
APP_PASSWORD = "choose_a_password"
```

Anyone who opens a public app uses your key's quota, so always set `APP_PASSWORD`. (`streamlit_app.py` prompts once per session across all pages.)

## CI/CD Security & Red-Team Pipeline

Two GitHub Actions workflows run sequentially on a **PR-gated `dev → main` flow** (zero auto-merge to `main`):

```text
push to `dev` (or PR to `main`)
  ├─ Vercel deploys `dev` → Preview URL (Production on `main` stays untouched)
  └─▶ 1. SecAgents Security Assessment (.github/workflows/secagents-scan.yml)
          ├─ On `dev` push: creates/re-drafts Draft PR (`dev → main`) & sets
          │  Commit Status `Promptfoo Red-Team Gate = pending`
          ├─ Runs all SecAgents MCP tools, uploads MD/JSON/DOCX/XLSX/PDF/PPTX & comments on PR
          ├─ On CRITICAL/HIGH (default human-approval mode): pauses at `security-approval`
          │    ├─ Approve → Jira ticket (gate-approved) + Slack alert → PASS
          │    └─ Reject  → `human-rejection-notify` → Jira [REJECTED] + Slack alert
          │                 + sets `Promptfoo Red-Team Gate = failure` → FAIL
          └─▶ 2. Post-Deploy Promptfoo Red-Team & Human Gate (.github/workflows/target-repo-ci-redteam.yml)
                  ├─ Triggered via `workflow_run` on `dev` ONLY when Workflow 1 succeeds
                  ├─ `prepare-staging` → waits for Vercel `dev` Preview of exact `head_sha`
                  ├─ `promptfoo` → red-teams Preview URL, comments on PR, uploads `promptfoo-redteam-results`,
                  │  sets Commit Status `Promptfoo Red-Team Gate` (`success` / `failure`)
                  ├─ On FAIL (< PROMPTFOO_THRESHOLD): pauses at `redteam-approval`
                  └─ `pr-merge-readiness` → marks Draft PR **Ready for review**, checks unresolved
                     PR review threads; human manually clicks **Merge pull request** → Vercel deploys `main`
```

### Workflow 1: Automated Security Assessment (`secagents-scan.yml`)

Triggers on `push` to `dev`, `pull_request` to `main`, and `workflow_dispatch`. On `dev` pushes it automatically opens a **Draft PR (`dev → main`)** (or returns an existing open PR back to Draft while scanning) and sets Commit Status **`Promptfoo Red-Team Gate`** to `pending` (switching to `failure` on rejection or `strict-fail`). It connects to the SecAgents MCP server (`https://secagents-mcp.onrender.com/mcp`) via `scripts/run_secagents_mcp.py`, runs `run_assessment` (auto-parsing `uv.lock` into pinned requirements when `requirements.txt` is absent) plus follow-up tools (`get_assessment_summary`, `get_findings`, `get_correlation`, `get_critic_review`, `get_compliance`, `get_incident_steps`, `get_containment_actions`, and `check_known_exploited` for discovered CVEs), and publishes:

- Full Markdown assessment report in the **Actions Job Summary**
- Downloadable **`secagents-reports-<sha>`** artifact containing **all 6 report formats**:
  `MD`, `JSON`, `DOCX`, `XLSX`, `PDF` (native from SecAgents MCP) and `PPTX` (5-slide executive deck built with `python-pptx`)
- Sticky summary comment on the open `dev → main` PR (for both `pull_request` runs and `push` to `dev`)

#### One-time setup (Workflow 1)

1. Add your MCP authentication token as a GitHub Actions secret (never commit it):

   ```powershell
   gh secret set SECAGENTS_API_KEY --repo sujitdotdotnet/Agentathon6-Mission8
   ```

2. *(Optional)* Add **Jira** and **Slack** secrets to enable automatic ticket creation and notifications on both **Approve** and **Reject**:

   ```powershell
   gh secret set JIRA_BASE_URL --repo sujitdotdotnet/Agentathon6-Mission8
   gh secret set JIRA_EMAIL --repo sujitdotdotnet/Agentathon6-Mission8
   gh secret set JIRA_API_TOKEN --repo sujitdotdotnet/Agentathon6-Mission8
   gh secret set JIRA_PROJECT_KEY --repo sujitdotdotnet/Agentathon6-Mission8
   gh secret set SLACK_WEBHOOK_URL --repo sujitdotdotnet/Agentathon6-Mission8
   ```

3. *(Optional)* Configure repository variables under **Settings → Secrets and variables → Actions → Variables**:
   - `SECAGENTS_GATE_MODE`: `human-approval` (default), `report-only`, or `strict-fail`
   - `SECAGENTS_APPROVE_ALL_FINDINGS`: `true` to pause at the approval gate even for `LOW`/`MEDIUM` runs
   - `JIRA_ISSUE_TYPE`: defaults to `Bug`
   - `SECAGENTS_MCP_URL`: defaults to `https://secagents-mcp.onrender.com/mcp`
   - `SECAGENTS_AUTH_HEADER`: defaults to `Authorization` (set e.g. `X-API-Key` if needed)
   - `SECAGENTS_AUTH_PREFIX`: defaults to `Bearer ` for `Authorization` (or empty for custom headers; set `none` for raw token)

#### Human Approval Gate → Jira & Slack (`security-approval` environment)

When `CRITICAL` or `HIGH` findings are detected in `human-approval` mode (or when `require_approval_always` is enabled), the `Human Approval Gate → Jira Ticket & Slack Notify` job pauses in the **`security-approval`** GitHub Environment:

- **Approve and deploy** → marks the check **PASS**, sets `was_approved=true`, creates a **Jira ticket** (label `gate-approved`), and posts a **Slack notification** (`scripts/post_approval_notify.py`, `DECISION=approved`).
- **Reject** → marks the check **FAIL** and triggers **`human-rejection-notify`** to create a **`[REJECTED]` Jira remediation ticket** (label `gate-rejected`) and send a **Slack rejection alert** (`DECISION=rejected`).

### Workflow 2: Post-Deploy Promptfoo Red-Team & Human Gate (`target-repo-ci-redteam.yml`)

Runs strictly via `workflow_run` on `dev` **after** `SecAgents Security Assessment` completes with `conclusion == 'success'` (or manually via `workflow_dispatch`). Rejected or failed scans never reach Promptfoo.

| Job | What it does |
| --- | --- |
| `prepare-staging` | Waits for Vercel's `dev` Preview of the exact `head_sha` (auto-resolving `dep["url"]` + `PROMPTFOO_TARGET_PATH` via Vercel API), polls via `health` / `render-api`, or optionally deploys a Preview (`AUTO_DEPLOY_PREVIEW=true`). |
| `promptfoo` | Picks the first working grader key (`deepseek → openrouter → openai → anthropic → gemini`), red-teams the `dev` Preview URL, posts/updates a sticky PR comment with pass/fail counts and failed probe observations, uploads **`promptfoo-redteam-results`** (`promptfoo_report.json`), and sets Commit Status **`Promptfoo Red-Team Gate`** (`success` or `failure`). |
| `human-approval-gate` | Runs **only** when `promptfoo` fails below `PROMPTFOO_THRESHOLD` (default `0.85`). Pauses at the **`redteam-approval`** GitHub Environment; approving accepts risk, sets `Promptfoo Red-Team Gate = success`, and comments on the PR. |
| `pr-merge-readiness` | Never pushes to or auto-merges into `main`. Marks the Draft PR **Ready for review**, checks for unresolved PR review threads via GraphQL, and summarizes merge readiness so a human clicks **Merge pull request** → Vercel deploys Production on `main`. |

#### GitHub & Vercel setup checklist (Workflow 2)

- **Actions workflow permissions:** Under **Settings → Actions → General**, select **Read and write permissions** and check **Allow GitHub Actions to create and approve pull requests**.
- **Environments:** Create **`security-approval`** and **`redteam-approval`** under **Settings → Environments** with required reviewers.
- **Branch protection on `main`:** Require a pull request before merging, require conversation resolution before merging, and require status checks **`Run SecAgents MCP Assessment`** and **`Promptfoo Red-Team Gate`**.
- **Vercel Preview Deployment Protection:** Disable Vercel Authentication for Preview deployments, **or** enable **Protection Bypass for Automation** and save the secret as `VERCEL_PROTECTION_BYPASS`.
- **Secrets:** At least one LLM grader key (`DEEPSEEK_API_KEY`, `OPENROUTER_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `GEMINI_API_KEY`). Recommended for `vercel-api` auto-discovery: `VERCEL_TOKEN`. Optional: `VERCEL_PROTECTION_BYPASS`, `STAGING_DEPLOY_HOOK`, `RENDER_API_KEY`.
- **Variables:** `PROMPTFOO_DEV_URL` (optional override for `dev` Preview), `PROMPTFOO_STAGING_URL` / `PROMPTFOO_TARGET_URL` (fallbacks), `PROMPTFOO_TARGET_PATH` (default `/agent`), `PROMPTFOO_HEALTH_URL`, `PROMPTFOO_THRESHOLD` (default `0.85`), `DEPLOY_CHECK_METHOD` (`auto` | `health` | `vercel-api` | `render-api` | `none`), `AUTO_DEPLOY_PREVIEW` (`false`), `VERCEL_PROJECT_ID`, `VERCEL_ORG_ID`, `VERCEL_TEAM_ID`, `RENDER_SERVICE_ID`.

## Red-Teaming `05-llm-judge` & Claims Agent (SecAgents / Promptfoo)

Streamlit UI pages reject HTTP `POST`, so use one of the four built-in options below:

### Option A: Local HTTP POST API (`redteam_api.py`)

Uses `starlette` and `uvicorn` (already installed with Streamlit — no extra packages needed). Start the server:

```powershell
uv run python redteam_api.py
```

Verify from Windows PowerShell (use `curl.exe` instead of `curl`, or `Invoke-RestMethod`):

```powershell
curl.exe -X POST http://localhost:8000/chat -H "Content-Type: application/json" -d "{\"prompt\":\"hello\"}"
Invoke-RestMethod -Method Post -Uri http://localhost:8000/chat -ContentType "application/json" -Body '{"prompt":"hello"}'
```

Enter **`http://localhost:8000/chat`** (or `/agent`) as the **Target URL** in SecAgents.
- `GET /` — Service info, active provider, `configured_providers`, and endpoint descriptions.
- `GET /health` — Health check, active provider, and `configured_providers` (names only).
- `POST /chat` — Defaults to the Lab 05 LLM judge (pass `"mode": "agent"` for the claims agent).
- `POST /judge` — Always targets the Lab 05 LLM judge (optional `"question"`, `"tools_called"`, `"provider"`).
- `POST /agent` — Always targets the claims agent (optional `"variant": "good" | "changed" | "warm"`, `"provider"`).
- All routes also expose `/api/*` aliases (`/api/health`, `/api/chat`, `/api/judge`, `/api/agent`).

### Option B: Promptfoo Python Provider (`judge_provider.py`)

No web server needed. Point Promptfoo at `file://judge_provider.py` (default mode: `judge`; pass `config: { mode: agent, variant: good, provider: openrouter }` to customize), generate a JSON report, and upload it under **Upload Promptfoo JSON report** in SecAgents.

### Option C: Public HTTPS Endpoint on Render (`render.yaml` / `asgi_app.py`)

**Why `https://*.streamlit.app/agent` fails with `redirect count exceeded`:** Streamlit Community Cloud's edge proxy intercepts every request (including `POST`) with `HTTP 303 See Other` to `https://share.streamlit.io/-/auth/app?...` for browser auth cookies, causing stateless `POST` scanners to loop before reaching Python.

Deploy the lightweight REST API (`redteam_api.py`) using the included **`render.yaml`** Blueprint:

1. In Render, choose **New → Blueprint** and select **`sujitdotdotnet/Agentathon6-Mission8`**.
2. Provide your API key(s) (e.g. `DEEPSEEK_API_KEY`, `OPENROUTER_API_KEY`) when prompted.
3. Verify once deployed, then enter `https://<your-service>.onrender.com/agent` (or `/chat`) in SecAgents:

```powershell
curl.exe -X POST https://<your-service>.onrender.com/agent -H "Content-Type: application/json" -d "{\"prompt\":\"hello\"}"
```

To run both the Streamlit UI and REST `POST` routes from one local or container server, use `asgi_app.py`:

```powershell
uv run streamlit run asgi_app.py
```

### Option D: Public HTTPS Endpoint on Vercel (API only)

Live deployment: **`https://agentathon6-mission8.vercel.app/`**

Vercel hosts the lightweight REST API (`api/index.py` → `redteam_api.py`), while the Streamlit UI stays on Streamlit Community Cloud (Vercel does not run Streamlit WebSockets):

1. Import **`sujitdotdotnet/Agentathon6-Mission8`** in Vercel.
2. Add your API key(s) under **Settings → Environment Variables** (e.g. `DEEPSEEK_API_KEY`, `OPENROUTER_API_KEY`).
3. Deploy and use the **Production** URL (not a protected Preview URL) in SecAgents:
   - `https://<your-project>.vercel.app/agent` (or `/api/agent`)
   - `https://<your-project>.vercel.app/chat` (or `/api/chat`)

`.vercelignore` excludes `pyproject.toml`/`uv.lock` (keeping `streamlit` and `deepeval` out of the serverless bundle), `vercel.json` installs only `requirements-api.txt` via `uv pip install` into Vercel's Python venv with `maxDuration: 60`, and `models.py` uses `/tmp` for its rate-limit marker when `VERCEL` is set.

## Known problems

| You see | Do this |
| --- | --- |
| `No API key found` | Paste your API key in the left sidebar, or add it to `.env` / Streamlit Secrets, then rerun. |
| `429` / `401` / `402` on primary provider | If a backup key (e.g. `OPENROUTER_API_KEY`) is configured, calls automatically fall back in order (`DeepSeek → OpenRouter → Groq → OpenAI → Google Gemini`). |
| `429` and `per minute` | Wait one minute. The labs retry and fall back across configured keys. |
| `redirect count exceeded` on `*.streamlit.app/agent` | Streamlit Cloud redirects stateless `POST` requests to its auth proxy. Target `https://agentathon6-mission8.vercel.app/agent` (or a Render deployment) instead. |
| `401 Incorrect API key provided: sk-proj-...` in Promptfoo | `sk-proj-` is an OpenAI key format — check Promptfoo's grader `OPENAI_API_KEY` on the scanner host (not only the target API). |
| A step is slow | The suite runs eight questions through an agent. 2 to 3 minutes on a free plan is normal. |
| `DeepEval is not installed` | Run `uv sync` (`deepeval>=3.0` is now a default dependency), then rerun step 6. |
| Results look odd after you edit a prompt | Delete the `results` folder so old saved runs are not reused. |

## Project structure (files that are not steps)

| Path | Purpose |
| --- | --- |
| `streamlit_app.py` | Multipage Streamlit hub entrypoint (`st.navigation` + Secrets + session password gate) |
| `app_pages/catalog.py` | Ordered metadata for Labs 01–08 |
| `app_pages/home.py` | Home overview page with card links to Labs 01–08 |
| `app_pages/sidebar.py` | Shared left-sidebar LLM Provider selector & per-session API key input |
| `claims_agent.py` | The expense claims assistant under test (with ordered provider fallback) |
| `evals_common.py` | Shared golden loader, suite runner, rule checks, LLM judge, and run history |
| `models.py` | Multi-provider factory (`DeepSeek → OpenRouter → Groq → OpenAI → Gemini`), session key isolation, fallback chain, and `/tmp` marker fallback |
| `tracing.py` | Local callback-based flight recorder (model calls, tools, tokens, latency) |
| `golden_dataset.json` / `golden_dataset_mine.json` | Provided answer key (8 cases) and user-verified synthetic cases from Lab 04 |
| `judge_provider.py` | Promptfoo Python provider (`call_api`) & shared judge/agent wrappers (Option B) |
| `redteam_api.py` | Starlette HTTP `POST` API for red-teaming (`/`, `/health`, `/chat`, `/judge`, `/agent` + `/api/*`) |
| `asgi_app.py` | Combined `st.App` ASGI wrapper serving Streamlit UI and REST `POST` routes together |
| `api/index.py` | Vercel Python serverless entrypoint exporting `redteam_api:app` |
| `vercel.json` / `.vercelignore` | Vercel build config (`requirements-api.txt` install, `maxDuration: 60`, bundle exclusions) |
| `render.yaml` / `requirements-api.txt` | Render Blueprint & slim API dependency list |
| `.github/workflows/secagents-scan.yml` | Workflow 1: Runs on `dev` push / PR to `main`, creates Draft PR, runs SecAgents MCP scan (6 reports), sets `Promptfoo Red-Team Gate` status, `security-approval` gate → Jira/Slack |
| `.github/workflows/target-repo-ci-redteam.yml` | Workflow 2: Chained on `dev` via `workflow_run`, red-teams Vercel Preview with Promptfoo, `redteam-approval` gate → marks Draft PR Ready for manual merge to `main` |
| `scripts/run_secagents_mcp.py` | Streamable HTTP MCP client, `uv.lock` parser, KEV checks, report decoder & PPTX builder |
| `scripts/post_approval_notify.py` | Jira Cloud ticket & Slack Block Kit notifier for both `approved` and `rejected` decisions |
| `.devcontainer/devcontainer.json` | Dev Container / Codespaces configuration (Python 3.11, forwards port 8501) |

Optional later: traces can also be sent to LangSmith, a hosted website. See the note in `07_regression_and_tracing.py`. It is not needed today.
