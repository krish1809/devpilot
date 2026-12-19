# DevPilot

**An AI software engineer that turns GitHub issues into tested pull requests — and never ships
without a human's approval.**

[![CI](https://github.com/krish1809/devpilot/actions/workflows/ci.yml/badge.svg)](https://github.com/krish1809/devpilot/actions/workflows/ci.yml)

**[▶ Live demo](https://devpilot-pied.vercel.app)** — a read-only showcase of real runs (click
*View the demo*, no account needed; the free API server may take ~1 min to wake up).

Point DevPilot at an issue. It indexes the repository, finds the file that's actually broken,
plans a fix, edits the code, runs the project's tests in a locked-down Docker sandbox, and shows
you the diff, the plan and a full trace. Only when you click **Approve** does it push a branch and
open the pull request.

<p align="center">
  <img src="docs/images/demo.gif" alt="DevPilot showcase: a run's plan, diff, retrieved context, trace and pull request" width="860">
</p>

<table>
  <tr>
    <td width="50%"><a href="docs/images/run-detail.png"><img src="docs/images/run-detail.png" alt="A run: plan, timeline, diff, retrieved context, LLM and MCP trace, PR link"></a></td>
    <td width="50%"><a href="docs/images/benchmarks.png"><img src="docs/images/benchmarks.png" alt="SWE-bench Lite results per configuration and per instance"></a></td>
  </tr>
  <tr>
    <td align="center"><sub>One run, end to end: plan · timeline · diff · retrieved context · trace · PR</sub></td>
    <td align="center"><sub>SWE-bench Lite results, scored by the official harness</sub></td>
  </tr>
</table>

**Example:** [issue #4](https://github.com/krish1809/devpilot-demo/issues/4) only said *"the
weather report shows the wrong Celsius temperature"*. DevPilot retrieved the related code, traced
the bug past `weather.py` (the file the issue talks about) to the conversion helper in `units.py`,
fixed `5 / 8` → `5 / 9`, passed the tests in the sandbox in ~18 s using ~2.3k tokens, and — after
approval — opened [PR #5](https://github.com/krish1809/devpilot-demo/pull/5).

## Highlights

- **A durable agent, not a single prompt.** A [LangGraph](https://www.langchain.com/langgraph)
  state graph — retrieve → plan → code → test (bounded repair loop) → review → human approval →
  publish — checkpointed to Postgres after every step. Runs execute in the background, can be
  cancelled, resumed after a crash, and wait indefinitely for a decision (the paused graph
  survives a server restart). Every run is capped on attempts, LLM calls, tokens and time.
- **Untrusted code stays in a box.** Repository tests run only in a disposable Docker container:
  no network, CPU/memory/PID limits, non-root, hard timeout. Nothing from the repo runs on the host.
- **Human-in-the-loop, enforced.** An approval is bound to the SHA-256 of the exact diff and the
  base commit you reviewed; if anything changed, publishing refuses. Patches that newly add
  environment access, process execution or network calls are flagged before you approve.
- **Repository RAG.** Code is chunked (Python by top-level definitions), embedded locally
  (`bge-small`, no API key) into **pgvector**, and searched with a hybrid of vector similarity and
  Postgres full-text search (reciprocal-rank fusion, traceback boosting). Large repos are embedded
  lazily at query time. The planner uses it to *localize* the file when the issue doesn't say.
- **Its own MCP server.** The agent's sandbox runs go through `devpilot-tools`, a
  [Model Context Protocol](https://modelcontextprotocol.io) server bound per process to one run and
  a permission policy: `run_tests` only runs the task's configured command, file reads are confined
  and refuse secrets, and every call — allowed or denied — lands in an audit log.
- **Prompt-injection aware.** Issue text, files and tool output are treated as hostile: wrapped in
  untrusted-data tags, secrets never enter prompts, the agent can't be steered into `.env` or CI
  files. A test suite runs the agent against a deliberately malicious repository.
- **Evaluated, honestly.** A harness runs DevPilot on **SWE-bench Lite** and scores every patch with
  the **official SWE-bench harness**, comparing configurations (see below).
- **Inspectable.** Per-run timeline, plan, retrieved context, LLM-call trace (tokens, latency),
  MCP tool-call audit, and graph checkpoints — all in the UI.

## Results

**Retrieval matters for root-cause fixes** ([report](docs/eval/phase6-rag.md)). On 5 multi-file
repos where the issue never names the buggy file, both configurations made the tests pass, but
only retrieval fixed the *actual* bug every time:

| Config | Tests pass | Fixed the buggy file (not a workaround) | Avg tokens |
|---|---|---|---|
| No retrieval (file list only) | 5/5 | 2/5 | 2,483 |
| Hybrid RAG | 5/5 | **5/5** | 1,990 |

<!-- swebench:start -->
**SWE-bench Lite** ([method](docs/eval/README.md)) — a seeded random sample of 20 real issues from Django, Matplotlib, Pylint, scikit-learn, Sphinx and SymPy, run with a free-tier open-weight model (`openai/gpt-oss-120b` on Groq) and scored by the official SWE-bench harness. The agent sees only the issue text; the benchmark's tests stay hidden.

| Config | Resolved | Resolve rate (95% CI) |
|---|---|---|
| **RAG, issue only** (realistic) | 4/20 | 20% (8%–42%) |
| Oracle file, no retrieval | 7/20 | 35% (18%–57%) |
| Oracle file + RAG context | 4/20 | 20% (8%–42%) |
| Reference (gold) patch — environment ceiling | 20/20 | 100% (84%–100%) |

[Full report](docs/eval/phase7-lite-s20-seed7.md) · [the exact patches scored](docs/eval/predictions/lite-s20-seed7.jsonl) · [earlier agent version](docs/eval/phase7-lite-s20-seed7-v1-nogate.md)

Read it as a capability demonstration with wide confidence intervals, not a leaderboard claim.
<!-- swebench:end -->

What evaluation already changed in the agent: SEARCH/REPLACE editing with excerpts for large files
(whole-file rewrites don't fit real repositories), lazy embedding (CPU embedding of a 12k-chunk repo
would take ~15 min), and a syntax gate after early patches failed on an `IndentationError` before a
single test ran.

## Architecture

```mermaid
flowchart LR
  UI["Next.js UI<br/>tasks · runs · approve · benchmarks"] -->|REST + SSE| API["FastAPI"]
  API --> PG[("PostgreSQL + pgvector<br/>tasks · runs · events · traces<br/>LangGraph checkpoints · RAG index")]
  API -->|background run| G["LangGraph agent"]
  G -->|plan / code| LLM["LLM fallback chain<br/>Groq → Gemini"]
  G -->|hybrid search| PG
  G -->|MCP over stdio| MCP["devpilot-tools<br/>MCP server"]
  MCP -->|audited| PG
  MCP --> SB["Docker sandbox<br/>no network · limits · non-root"]
  G -->|after approval| GH["GitHub<br/>branch + PR"]
```

```mermaid
flowchart LR
  P[prepare<br/>clone at pinned SHA<br/>baseline test] --> R[retrieve] --> PL[plan<br/>+ localize] --> C[code] --> T[test]
  C -->|edit rejected| C
  T -->|fails, attempts left| C
  T -->|out of attempts| F[fail]
  T -->|passes| RV[review<br/>guards + risk warnings]
  RV -->|refused| X[review_failed]
  RV --> H{{human approval<br/>graph paused}}
  H -->|approve| PUB[publish PR]
  H -->|reject| REJ[rejected]
```

## Tech stack

| Area | Technology |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic |
| Agent | LangGraph (+ Postgres checkpointer), provider-neutral LLM client |
| Retrieval | pgvector, Postgres full-text search, fastembed (`BAAI/bge-small-en-v1.5`, ONNX) |
| Tools | MCP Python SDK 2.x (stdio), Docker sandbox, git, GitHub REST |
| Frontend | Next.js 14, TypeScript, Tailwind |
| Accounts | JWT auth with per-user session revocation; [Sign in with Google](docs/google-sign-in.md) (ID token verified by the API); [password reset](docs/password-reset.md) with hashed single-use tokens, generic responses and rate limits; email via Resend |
| Quality | pytest (≈270 tests incl. a real Postgres/pgvector test DB), Vitest + Testing Library, Ruff, ESLint, GitHub Actions |
| Evaluation | SWE-bench Lite + the official `swebench` harness |

## Run it locally

Requirements: Docker, Python 3.11+, Node 20+, Git, a free [Google AI Studio](https://aistudio.google.com)
(Gemini) and/or [Groq](https://console.groq.com) API key, and, for opening PRs, a GitHub token or
the authenticated `gh` CLI. With `LLM_PROVIDER=fallback` the agent tries Groq first and falls
back to Gemini when a key hits its limit (order: `LLM_CHAIN_ORDER`).

```bash
docker compose up -d postgres                 # Postgres 17 + pgvector
cd apps/api && python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp ../../.env.example .env                    # set GROQ_API_KEY (and GITHUB_TOKEN if no gh CLI)
alembic upgrade head
docker pull python:3.11-slim                  # the sandbox image
uvicorn app.main:app --reload                 # http://localhost:8000/docs

cd ../web && npm install && npm run dev       # http://localhost:3000
```

Sign up, open **Tasks**, import a GitHub issue (or point at any git URL), press **Run agent**,
review, approve. Checks: `make check` (backend) · `npm run lint && npm test && npm run build` (web).
Locally, password-reset emails go to the API's terminal (`EMAIL_BACKEND=console`): use
*Forgot password?* and open the printed link.

Public deployment is a read-only showcase (`DEMO_MODE=true`) — see [docs/DEPLOY.md](docs/DEPLOY.md).

## Limitations (honest)

- **Single-file fixes.** The agent edits exactly one file per run (every SWE-bench Lite reference
  patch does too); multi-file changes are out of scope.
- **Free-tier models.** Patch quality and speed are bounded by free tiers (Gemini Flash via Google
  AI Studio, `gpt-oss-120b` on Groq, 200k tokens/day); a Gemini call can take 30 s–3 min when the
  free tier is busy. Stronger paid models would score higher; the provider is configuration.
- **Runs live in the API process** (background threads), not a separate worker; progress
  streams to the browser over SSE.
- **The hosted site is a showcase.** Running the agent needs Docker and an LLM key, so it runs
  locally; the public site shows recorded runs.
- Deliberately out of scope for a portfolio project: multi-tenancy, billing, Kubernetes, a GitHub
  App ([docs/PLAN.md](docs/PLAN.md)).

## Documentation

[Walkthrough (how it all works)](docs/WALKTHROUGH.md) · [Plan & phases](docs/PLAN.md) · [Progress](docs/PROGRESS.md) · [API](docs/API.md) ·
[Security](docs/SECURITY.md) · [Evaluation](docs/eval/README.md) · [Deploy](docs/DEPLOY.md)
