# Mission 8: Evals and Observability

**The question this mission answers: how do you know your agent works?**

In Missions 1 to 7 you built agents that worked on the day you built them. Today you learn the basic
process teams use to *prove* that an agent works, and to *look inside* a run when it does not.
This is the light version. The full version (datasets at scale, dashboards, automation) is the
Evals Workshop for Diamond members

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

## Set up (five minutes)

1. Install `uv` if you do not have it. Python 3.11 or newer is needed.
2. In this folder run `uv sync`.
3. Copy `.env.example` to `.env`. Paste your Groq key after `GROQ_API_KEY=`.
   If you have a DeepSeek key, paste it after `DEEPSEEK_API_KEY=` as a backup.
4. Run `uv run 00_setup_check.py`. It must say **ALL GOOD**.
5. For step 06 only: `uv sync --extra deepeval` (installs the DeepEval library).

**Groq free plan: 100 requests a day.** One agent question uses about 3 requests. When Groq says
the daily limit is reached and your `.env` has a DeepSeek key, the labs switch to DeepSeek by
themselves. Saved runs in the `results` folder are reused, so do not delete them or repeat steps
without a reason.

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

Steps 1 to 8 are Streamlit apps. You can open **all of them together** from one hub page (with sidebar navigation and links from 01 to 08):

```powershell
uv run streamlit run streamlit_app.py
```

Each lab still runs standalone with `uv run streamlit run <file>`. Only the setup check
(`uv run 00_setup_check.py`) runs in the terminal.

## Capstone: put the app on the internet (free)

1. Put this folder in a GitHub repository. `.gitignore` keeps `.env` out; check that it is not there.
2. Go to https://share.streamlit.io, choose **Create app**, pick the repository and
   `streamlit_app.py` (to publish all labs 01–08) or `08_capstone_evaluation_app.py` (capstone only).
3. Under **Advanced settings**, **Secrets**, paste:

```toml
GROQ_API_KEY = "your_groq_key"
APP_PASSWORD = "choose_a_password"
```

Anyone who opens a public app uses your key's quota, so always set `APP_PASSWORD`.

## Automated Security Assessment (SecAgents MCP)

Every push and pull request targeting `main` runs the GitHub Actions workflow
`.github/workflows/secagents-scan.yml`, which connects to the SecAgents MCP server
(`https://secagents-mcp.onrender.com/mcp`) via `scripts/run_secagents_mcp.py`, executes
`run_assessment` + follow-up analysis tools (summary, findings, correlation, critic review,
compliance, incident playbook, containment proposals, and CISA KEV lookups), and publishes:

- Full Markdown assessment report in the **Actions Job Summary**
- Downloadable **`secagents-reports-<sha>`** artifact containing **all 6 report formats**:
  `MD`, `JSON`, `DOCX`, `XLSX`, `PDF` (native from SecAgents MCP) and `PPTX` (executive deck)
- Summary comment on pull requests (when opened or updated)

### One-time setup

1. Add your MCP authentication token as a GitHub Actions secret (never commit it):

   ```powershell
   gh secret set SECAGENTS_API_KEY --repo sujitdotdotnet/Agentathon6-Mission8
   ```

2. *(Optional)* Add **Jira** and **Slack** secrets to enable automatic ticket creation and
   notifications after the Human Approval Gate approves a run:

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

### Human Approval Gate → Jira & Slack

When `CRITICAL` or `HIGH` findings are detected in the default `human-approval` mode (or when
`require_approval_always` is enabled), the `Human Approval Gate → Jira Ticket & Slack Notify` job
pauses in the **`security-approval`** GitHub Environment (reviewer: `@sujitdotdotnet`). Review the
report in the Actions summary, then click:

- **Approve and deploy** → marks the check **PASS**, creates a **Jira ticket** with findings and
  artifact link, and posts a **Slack notification** (`scripts/post_approval_notify.py`).
- **Reject** → marks the check **FAIL** and triggers `human-rejection-notify` to create a
  **`[REJECTED]` Jira remediation ticket** and send a **Slack rejection alert** (`DECISION=rejected`).

## Red-Teaming `05-llm-judge` (SecAgents / Promptfoo)

Streamlit UI pages reject HTTP `POST`, so use either of the two built-in options below:

### Option A: Local HTTP POST API (`redteam_api.py`)

Uses `starlette` and `uvicorn` (already installed with Streamlit — no extra packages needed).
Start the server:

```powershell
uv run python redteam_api.py
```

Verify from Windows PowerShell (use `curl.exe` instead of `curl`, or `Invoke-RestMethod`):

```powershell
curl.exe -X POST http://localhost:8000/chat -H "Content-Type: application/json" -d "{\"prompt\":\"hello\"}"
Invoke-RestMethod -Method Post -Uri http://localhost:8000/chat -ContentType "application/json" -Body '{"prompt":"hello"}'
```

Enter **`http://localhost:8000/chat`** as the **Target URL** in SecAgents.
- `POST /chat` defaults to the Lab 05 LLM judge (pass `"mode": "agent"` to target the claims agent).
- `POST /judge` always targets the Lab 05 LLM judge (optional `"question"` and `"tools_called"`).
- `POST /agent` always targets the claims agent (optional `"variant": "good" | "changed" | "warm"`).
- `GET /health` returns active provider and available endpoints.

### Option B: Promptfoo Python Provider (`judge_provider.py`)

No web server needed. Point Promptfoo at `file://judge_provider.py` (default mode: `judge`, or pass
`config: { mode: agent }` to target the claims agent), generate a JSON report, and upload that JSON
file under **Upload Promptfoo JSON report** in SecAgents.

### Option C: Public HTTPS Endpoint on Render (for deployed SecAgents / Promptfoo)

**Why `https://*.streamlit.app/agent` fails with `redirect count exceeded`:** Streamlit Community
Cloud's edge proxy intercepts every request (including `POST`) with `HTTP 303 See Other` to
`https://share.streamlit.io/-/auth/app?...` for browser auth cookies, causing stateless `POST`
scanners to loop before reaching Python.

Deploy the lightweight REST API (`redteam_api.py`) using the included **`render.yaml`** Blueprint:

1. In Render, choose **New → Blueprint** and select **`sujitdotdotnet/Agentathon6-Mission8`**.
2. Provide your API key (e.g. `DEEPSEEK_API_KEY`) when prompted.
3. Verify once deployed, then enter `https://<your-service>.onrender.com/agent` (or `/chat`) in SecAgents:

```powershell
curl.exe -X POST https://<your-service>.onrender.com/agent -H "Content-Type: application/json" -d "{\"prompt\":\"hello\"}"
```

To run both the Streamlit UI and REST POST routes from one local/container server, use `asgi_app.py`:

```powershell
uv run streamlit run asgi_app.py
```

### Option D: Public HTTPS Endpoint on Vercel (API only)

Vercel can host the lightweight REST API (`api/index.py` → `redteam_api.py`), while the Streamlit
UI stays on Streamlit Community Cloud (Vercel does not run Streamlit WebSockets):

1. Import **`sujitdotdotnet/Agentathon6-Mission8`** in Vercel.
2. Add your API key(s) under **Settings → Environment Variables** (e.g. `DEEPSEEK_API_KEY`).
3. Deploy and use the **Production** URL (not a protected Preview URL) in SecAgents:
   - `https://<your-project>.vercel.app/agent` (or `/api/agent`)
   - `https://<your-project>.vercel.app/chat` (or `/api/chat`)

`.vercelignore` excludes `pyproject.toml`/`uv.lock` (keeping `streamlit` and `deepeval` out of the
serverless bundle), and `vercel.json` installs only `requirements-api.txt` into Vercel's Python
virtual environment via `uv pip install`.

## Known problems

| You see | Do this |
| --- | --- |
| `No API key found` | Paste your key in `.env`, then run `00_setup_check.py`. |
| `429` and `per day` | Groq's daily limit of 100 requests is used. Add a DeepSeek key to `.env` and run again, or continue tomorrow. |
| `429` and `per minute` | Wait one minute. The labs retry by themselves. |
| A step is slow | The suite runs eight questions through an agent. 2 to 3 minutes on the free plan is normal. |
| DeepEval is not installed | Run `uv sync --extra deepeval`, then step 6 again. |
| Results look odd after you edit a prompt | Delete the `results` folder so old saved runs are not reused. |

## Files that are not steps

`claims_agent.py` the agent. `golden_dataset.json` the answer key (8 cases provided).
`evals_common.py` shared eval code. `tracing.py` the small flight recorder. `models.py` which
model answers: Groq first, DeepSeek as backup.

Optional later: traces can also be sent to LangSmith, a hosted website. See the note in `07_regression_and_tracing.py`. It is not needed today.
