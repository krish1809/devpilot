# SWE-bench Lite — DevPilot (lite-s20-seed7)

Seeded random sample of **20** of the 300 SWE-bench Lite test instances (seed 7); **20 attempted so far**. LLM `openai/gpt-oss-120b` (Groq free tier), embeddings `BAAI/bge-small-en-v1.5`. Patches scored with the **official SWE-bench harness** (`swebench.harness.run_evaluation`): an instance is resolved only if all FAIL_TO_PASS and PASS_TO_PASS tests pass.

The agent never sees the benchmark's tests (standard setting): it gets the issue text, retrieves/plans/edits one file, and the automated reviewer gates the diff.

| Config | Resolved | Resolve rate (95% CI) | Patch produced | Edited gold file | Avg LLM calls | Avg tokens | Avg time |
|---|---|---|---|---|---|---|---|
| **RAG, issue only** (realistic) | 4/20 | 20% (8%–42%) | 12/20 | 11/20 | 1.8 | 5,776 | 47s |
| Oracle file, no retrieval | 7/20 | 35% (18%–57%) | 12/20 | 20/20 | 1.7 | 4,354 | 22s |
| Oracle file + RAG context | 4/20 | 20% (8%–42%) | 11/20 | 20/20 | 1.6 | 5,748 | 25s |
| Reference (gold) patch — environment ceiling | 20/20 | 100% (84%–100%) | 20/20 | 20/20 | 0.0 | 0 | 0s |

## Why attempts failed

Each attempt is classified by its most fundamental cause (`app.evals.swebench.classify_outcome`). Infrastructure failures never reached the agent, so the attempted-only rate excludes them.

| Outcome | rag | oracle-file | oracle-file+rag |
|---|---|---|---|
| Resolved | 4 | 7 | 4 |
| Wrong fix (right file, tests fail) | 6 | 4 | 6 |
| Wrong file (retrieval missed the bug) | 4 | 0 | 0 |
| Edit did not apply to the file | 1 | 2 | 2 |
| Patch did not apply in the harness | 0 | 1 | 1 |
| Infrastructure (network, checkout, quota): not a real attempt | 5 | 6 | 7 |
| **Resolved of real attempts** | **4/15** (27%) | **7/14** (50%) | **4/13** (31%) |

Scored by: GitHub Actions https://github.com/krish1809/devpilot/actions/runs/39962068350.

| Instance | rag | oracle-file | oracle-file+rag | gold |
|---|---|---|---|---|
| django__django-11620 | ❌ validated | ❌ validated | ❌ validated | ✅ reference |
| django__django-11848 | ✅ validated | ✅ validated | ✅ validated | ✅ reference |
| django__django-12113 | ❌ validated | ❌ validated | ❌ validated | ✅ reference |
| django__django-12453 | ✅ validated | ✅ validated | ✅ validated | ✅ reference |
| django__django-12497 | ❌ error | ✅ validated | ❌ error | ✅ reference |
| django__django-12915 | ❌ validated | ✅ validated | ❌ validated | ✅ reference |
| django__django-13028 | ✅ validated | ✅ validated | ✅ validated | ✅ reference |
| django__django-13158 | ❌ error | ❌ error | ❌ error | ✅ reference |
| django__django-14672 | ❌ error | ❌ validated | ❌ validated | ✅ reference |
| django__django-16379 | ✅ validated | ✅ validated | ✅ validated | ✅ reference |
| matplotlib__matplotlib-23299 | ❌ validated | ❌ error | ❌ error | ✅ reference |
| pylint-dev__pylint-7228 | ❌ error | ❌ error | ❌ error | ✅ reference |
| scikit-learn__scikit-learn-11040 | ❌ validated | ❌ error | ❌ validated | ✅ reference |
| scikit-learn__scikit-learn-15535 | ❌ validated | ✅ validated | ❌ validated | ✅ reference |
| sphinx-doc__sphinx-8282 | ❌ error | ❌ error | ❌ error | ✅ reference |
| sphinx-doc__sphinx-8801 | ❌ error | ❌ error | ❌ error | ✅ reference |
| sympy__sympy-16988 | ❌ validated | ❌ validated | ❌ validated | ✅ reference |
| sympy__sympy-19487 | ❌ validated | ❌ validated | ❌ error | ✅ reference |
| sympy__sympy-21055 | ❌ error | ❌ error | ❌ error | ✅ reference |
| sympy__sympy-24213 | ❌ error | ❌ error | ❌ error | ✅ reference |

Legend: ✅ resolved · ❌ not resolved · · not scored yet · — not run. Status is the agent's final state (`validated` = a patch passed review; `review_failed`/`error` = no patch submitted).
