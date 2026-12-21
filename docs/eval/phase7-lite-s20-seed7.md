# SWE-bench Lite — DevPilot (lite-s20-seed7)

Seeded random sample of **20** of the 300 SWE-bench Lite test instances (seed 7); **20 attempted so far**. LLM `openai/gpt-oss-120b` (Groq free tier), embeddings `BAAI/bge-small-en-v1.5`. Patches scored with the **official SWE-bench harness** (`swebench.harness.run_evaluation`): an instance is resolved only if all FAIL_TO_PASS and PASS_TO_PASS tests pass.

The agent never sees the benchmark's tests (standard setting): it gets the issue text, retrieves/plans/edits one file, and the automated reviewer gates the diff.

| Config | Resolved | Resolve rate (95% CI) | Patch produced | Edited gold file | Avg LLM calls | Avg tokens | Avg time |
|---|---|---|---|---|---|---|---|
| **RAG, issue only** (realistic) | 4/20 | 20% (8%–42%) | 16/20 | 14/20 | 2.5 | 8,989 | 72s |
| Oracle file, no retrieval | 7/20 | 35% (18%–57%) | 18/20 | 20/20 | 2.5 | 6,921 | 39s |
| Oracle file + RAG context | 5/20 | 25% (11%–47%) | 17/20 | 20/20 | 2.6 | 10,371 | 78s |
| Reference (gold) patch — environment ceiling | 20/20 | 100% (84%–100%) | 20/20 | 20/20 | 0.0 | 0 | 0s |

## Why attempts failed

Each attempt is classified by its most fundamental cause (`app.evals.swebench.classify_outcome`). Infrastructure failures never reached the agent, so the attempted-only rate excludes them.

| Outcome | rag | oracle-file | oracle-file+rag |
|---|---|---|---|
| Resolved | 4 | 7 | 5 |
| Wrong fix (right file, tests fail) | 8 | 9 | 11 |
| Wrong file (retrieval missed the bug) | 6 | 0 | 0 |
| Edit did not apply to the file | 2 | 2 | 3 |
| Patch did not apply in the harness | 0 | 2 | 1 |
| **Resolved of real attempts** | **4/20** (20%) | **7/20** (35%) | **5/20** (25%) |

Scored by: GitHub Actions https://github.com/krish1809/devpilot/actions/runs/50859719851.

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
| matplotlib__matplotlib-23299 | ❌ validated | ❌ validated | ❌ validated | ✅ reference |
| pylint-dev__pylint-7228 | ❌ validated | ❌ validated | ❌ validated | ✅ reference |
| scikit-learn__scikit-learn-11040 | ❌ validated | ❌ error | ❌ validated | ✅ reference |
| scikit-learn__scikit-learn-15535 | ❌ validated | ✅ validated | ❌ validated | ✅ reference |
| sphinx-doc__sphinx-8282 | ❌ error | ❌ validated | ❌ validated | ✅ reference |
| sphinx-doc__sphinx-8801 | ❌ validated | ❌ validated | ❌ error | ✅ reference |
| sympy__sympy-16988 | ❌ validated | ❌ validated | ❌ validated | ✅ reference |
| sympy__sympy-19487 | ❌ validated | ❌ validated | ❌ validated | ✅ reference |
| sympy__sympy-21055 | ❌ validated | ❌ validated | ❌ validated | ✅ reference |
| sympy__sympy-24213 | ❌ validated | ❌ validated | ✅ validated | ✅ reference |

Legend: ✅ resolved · ❌ not resolved · · not scored yet · — not run. Status is the agent's final state (`validated` = a patch passed review; `review_failed`/`error` = no patch submitted).
