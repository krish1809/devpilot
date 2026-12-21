"""Phase 7: SWE-bench harness pieces (no network, no Docker, fake LLM)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.agents.graph import AgentDeps
from app.evals import swebench as sb
from app.models.eval import EvalResult
from tests.test_agent import FIX, ScriptedLLM
from tests.test_rag import HashEmbedder, _git_repo

PATCH = (
    "diff --git a/calculator.py b/calculator.py\n--- a/calculator.py\n+++ b/calculator.py\n"
    "@@ -1,2 +1,2 @@\n def add(a, b):\n-    return a - b\n+    return a + b\n"
)


@pytest.fixture(autouse=True)
def _plenty_of_disk(monkeypatch) -> None:  # noqa: ANN001
    """Keep these tests independent of the machine's free disk and of Docker Hub."""
    monkeypatch.setattr(sb, "free_disk_gb", lambda: 1000.0)
    monkeypatch.setattr(sb, "estimate_image_gb", lambda instance_id: 1.0)


def test_wilson_interval() -> None:
    assert sb.wilson_interval(0, 0) == (0.0, 0.0)
    lo, hi = sb.wilson_interval(5, 20)
    assert 0.10 < lo < 0.13 and 0.46 < hi < 0.50


def test_sample_is_seeded_and_sorted() -> None:
    insts = [sb.Instance(f"r__r-{i}", "o/r", "sha", "issue", PATCH) for i in range(50)]
    a, b = sb.sample(insts, 5, seed=7), sb.sample(insts, 5, seed=7)
    assert [i.instance_id for i in a] == [i.instance_id for i in b]
    assert [i.instance_id for i in a] == sorted(i.instance_id for i in a)
    assert a[0].gold_path == "calculator.py"


def _fixture_instance(tmp_path: Path, monkeypatch) -> sb.Instance:  # noqa: ANN001
    repo = _git_repo(tmp_path, {
        "calculator.py": "def add(a, b):\n    return a - b\n",
        "README.md": "Calculator. add() adds two numbers.\n",
    })  # fmt: skip
    from app.integrations import git_ops

    sha = git_ops.head_commit(repo)
    monkeypatch.setattr(sb, "prepare_checkout", lambda inst: repo)
    return sb.Instance("demo__calc-1", "demo/calc", sha, "add() subtracts instead of adding", PATCH)


def test_generate_runs_each_config_once_and_records_results(
    tmp_path: Path, db_session: Session, auth_headers: dict, agent_deps: AgentDeps, monkeypatch
) -> None:
    from app.services.user import get_user_by_email

    owner = get_user_by_email(db_session, "owner@example.com")
    inst = _fixture_instance(tmp_path, monkeypatch)
    agent_deps.settings = sb.eval_settings(agent_deps.settings)
    agent_deps.embedder_factory = HashEmbedder
    agent_deps.llm_factory = lambda: ScriptedLLM("TARGET: calculator.py\nPLAN:\n1. fix", FIX)

    run = sb.get_or_create_run(db_session, "t", [inst], ["rag", "oracle-file"], {"seed": 1})
    sb.generate(db_session, agent_deps, run, [inst], owner.id, keep_index=True, log=lambda m: None)
    sb.generate(db_session, agent_deps, run, [inst], owner.id, log=lambda m: None)  # resumable

    rows = db_session.query(EvalResult).filter_by(eval_run_id=run.id).all()
    assert sorted(r.config for r in rows) == ["oracle-file", "rag"]
    for r in rows:
        assert r.status == "validated" and r.resolved is None
        assert "+    return a + b" in r.patch
        assert r.localized is True and r.gold_path == "calculator.py"


def test_quota_exhaustion_stops_generation(
    tmp_path: Path, db_session: Session, auth_headers: dict, agent_deps: AgentDeps, monkeypatch
) -> None:
    from app.integrations.llm import LLMError
    from app.services.user import get_user_by_email

    owner = get_user_by_email(db_session, "owner@example.com")
    inst = _fixture_instance(tmp_path, monkeypatch)
    agent_deps.llm_factory = lambda: ScriptedLLM(
        LLMError("LLM returned 429: Rate limit reached on tokens per day (TPD)")
    )
    run = sb.get_or_create_run(db_session, "q", [inst], ["oracle-file"], {})
    with pytest.raises(sb.QuotaExhausted):
        sb.generate(db_session, agent_deps, run, [inst], owner.id, log=lambda m: None)
    assert db_session.query(EvalResult).filter_by(eval_run_id=run.id).count() == 0


def test_score_reads_official_reports(tmp_path: Path, db_session: Session, monkeypatch) -> None:
    run = sb.get_or_create_run(db_session, "s", [], ["rag"], {})
    for iid, patch in (("a__a-1", PATCH), ("b__b-2", None)):
        db_session.add(EvalResult(eval_run_id=run.id, instance_id=iid, repo="x/y",
                                  config="rag", status="validated", patch=patch))  # fmt: skip
    db_session.commit()

    def fake_harness(cmd, cwd, **kwargs):  # noqa: ANN001, ANN003
        iid, run_id = cmd[cmd.index("-i") + 1], cmd[cmd.index("-id") + 1]
        out = Path(cwd) / "logs" / "run_evaluation" / run_id / "devpilot-rag" / iid
        out.mkdir(parents=True)
        (out / "report.json").write_text(json.dumps({iid: {
            "resolved": True, "patch_successfully_applied": True,
            "tests_status": {"FAIL_TO_PASS": {"success": ["t1"], "failure": []}},
        }}))  # fmt: skip
        return type("P", (), {"stderr": "", "returncode": 0})()

    monkeypatch.setattr(sb, "SWEBENCH_PY", tmp_path / "python")
    (tmp_path / "python").write_text("")
    monkeypatch.setattr(sb.subprocess, "run", fake_harness)
    monkeypatch.setattr(sb, "_remove_instance_images", lambda iid: None)
    sb.score(db_session, run, workdir=tmp_path / "work", log=lambda m: None)

    by_id = {r.instance_id: r for r in db_session.query(EvalResult).all()}
    assert by_id["a__a-1"].resolved is True
    assert by_id["a__a-1"].score_detail["tests_status"]["FAIL_TO_PASS"] == {
        "success": 1,
        "failure": 0,
    }
    assert by_id["b__b-2"].resolved is False  # no patch → unresolved without running


def test_eval_endpoints(client: TestClient, db_session: Session, auth_headers: dict) -> None:
    run = sb.get_or_create_run(db_session, "api", [], ["rag"], {"seed": 3})
    db_session.add_all([
        EvalResult(eval_run_id=run.id, instance_id="a__a-1", repo="a/a", config="rag",
                   status="validated", patch=PATCH, resolved=True, localized=True),
        EvalResult(eval_run_id=run.id, instance_id="b__b-2", repo="b/b", config="rag",
                   status="error", resolved=False, localized=False),
    ])  # fmt: skip
    db_session.commit()

    assert client.get("/api/v1/evals").status_code == 401
    listed = client.get("/api/v1/evals", headers=auth_headers).json()
    summary = listed[0]["summary"][0]
    assert summary["config"] == "rag" and summary["resolved"] == 1 and summary["scored"] == 2
    assert summary["resolve_rate"] == 0.5

    assert summary["outcomes"]["resolved"] == 1 and summary["outcomes"]["wrong_file"] == 1
    assert summary["attempted"] == 2 and summary["attempted_resolve_rate"] == 0.5

    detail = client.get(f"/api/v1/evals/{run.id}", headers=auth_headers).json()
    assert len(detail["results"]) == 2 and detail["settings"] == {"seed": 3}
    assert [r["outcome"] for r in detail["results"]] == ["resolved", "wrong_file"]
    assert client.get("/api/v1/evals/999", headers=auth_headers).status_code == 404


def _queue_one(db_session: Session, name: str) -> object:
    run = sb.get_or_create_run(db_session, name, [], ["rag"], {})
    db_session.add(EvalResult(eval_run_id=run.id, instance_id="a__a-1", repo="x/y",
                              config="rag", status="validated", patch=PATCH))  # fmt: skip
    db_session.commit()
    return run


def _fake_harness_env(tmp_path: Path, monkeypatch, outcomes: list[bool]) -> None:  # noqa: ANN001
    """Each harness call either writes a resolved report (True) or fails (False)."""
    monkeypatch.setattr(sb, "SWEBENCH_PY", tmp_path / "python")
    (tmp_path / "python").write_text("")
    monkeypatch.setattr(sb, "_remove_instance_images", lambda iid: None)
    monkeypatch.setattr(sb, "_RETRY_PAUSE_SECONDS", 0)

    def harness(cmd, cwd, **kwargs):  # noqa: ANN001, ANN003
        if outcomes.pop(0):
            iid, run_id = cmd[cmd.index("-i") + 1], cmd[cmd.index("-id") + 1]
            out = Path(cwd) / "logs" / "run_evaluation" / run_id / "devpilot-rag" / iid
            out.mkdir(parents=True, exist_ok=True)
            (out / "report.json").write_text(json.dumps({iid: {"resolved": True}}))
            return type("P", (), {"stderr": "", "returncode": 0})()
        # no report.json: e.g. the image pull was reset by the network
        return type("P", (), {"stderr": "connection reset; org_ABC123", "returncode": 1})()

    monkeypatch.setattr(sb.subprocess, "run", harness)


def test_transient_harness_errors_are_retried_immediately(
    tmp_path: Path, db_session: Session, monkeypatch
) -> None:
    run = _queue_one(db_session, "t")
    _fake_harness_env(tmp_path, monkeypatch, [False, True])
    sb.score(db_session, run, workdir=tmp_path / "w", log=lambda m: None)
    db_session.expire_all()
    assert db_session.query(EvalResult).one().resolved is True


def test_persistent_harness_errors_become_infra_failures(
    tmp_path: Path, db_session: Session, monkeypatch
) -> None:
    run = _queue_one(db_session, "p")
    _fake_harness_env(tmp_path, monkeypatch, [False, False, False])
    sb.score(db_session, run, workdir=tmp_path / "w", log=lambda m: None)
    db_session.expire_all()
    r = db_session.query(EvalResult).one()
    assert r.resolved is False and r.score_detail["infra_failure"] == "harness_error"
    assert "org_ABC123" not in r.score_detail["stderr"]


# --------------------------------------------------------------------------- #
# Disk guards: stop cleanly (and resume later) instead of filling the disk
# --------------------------------------------------------------------------- #
def test_scoring_stops_before_building_an_image_when_disk_is_low(
    tmp_path: Path, db_session: Session, monkeypatch
) -> None:
    run = _queue_one(db_session, "low-score")
    outcomes = [True]
    _fake_harness_env(tmp_path, monkeypatch, outcomes)
    monkeypatch.setattr(sb, "free_disk_gb", lambda: 1.8)

    with pytest.raises(sb.LowDisk, match="1.8 GB free"):
        sb.score(db_session, run, workdir=tmp_path / "w", log=lambda m: None)

    assert outcomes == [True]  # the harness never ran
    db_session.expire_all()
    assert db_session.query(EvalResult).one().resolved is None  # still pending → resumable


def test_results_without_a_patch_are_scored_even_when_disk_is_low(
    db_session: Session, tmp_path: Path, monkeypatch
) -> None:
    run = sb.get_or_create_run(db_session, "low-nopatch", [], ["rag"], {})
    db_session.add(EvalResult(eval_run_id=run.id, instance_id="a__a-1", repo="x/y",
                              config="rag", status="review_failed", patch=None))  # fmt: skip
    db_session.commit()
    _fake_harness_env(tmp_path, monkeypatch, [])
    monkeypatch.setattr(sb, "free_disk_gb", lambda: 0.1)

    sb.score(db_session, run, workdir=tmp_path / "w", log=lambda m: None)  # no image needed

    assert db_session.query(EvalResult).one().resolved is False


def test_generation_stops_before_checkout_when_disk_is_low(
    tmp_path: Path, db_session: Session, auth_headers: dict, agent_deps: AgentDeps, monkeypatch
) -> None:
    from app.services.user import get_user_by_email

    owner = get_user_by_email(db_session, "owner@example.com")
    inst = _fixture_instance(tmp_path, monkeypatch)

    def no_checkout(_inst):  # noqa: ANN001, ANN202
        raise AssertionError("must not clone with a full disk")

    monkeypatch.setattr(sb, "prepare_checkout", no_checkout)
    monkeypatch.setattr(sb, "free_disk_gb", lambda: 0.5)
    run = sb.get_or_create_run(db_session, "low-gen", [inst], ["rag"], {})

    with pytest.raises(sb.LowDisk):
        sb.generate(db_session, agent_deps, run, [inst], owner.id, log=lambda m: None)
    assert db_session.query(EvalResult).filter_by(eval_run_id=run.id).count() == 0


def test_free_disk_gb_reports_the_tightest_filesystem(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.undo()  # use the real free_disk_gb, with faked filesystems
    free = {"docker": 3e9}
    monkeypatch.setattr(sb, "_docker_root", lambda: "docker")
    monkeypatch.setattr(
        sb.shutil,
        "disk_usage",
        lambda path: type("U", (), {"free": free.get(str(path), 50e9)})(),
    )
    assert sb.free_disk_gb() == pytest.approx(3.0)


def test_run_all_finishes_only_when_generation_and_scoring_are_both_done(
    monkeypatch,  # noqa: ANN001
) -> None:
    import argparse

    from scripts import swebench_eval as cli

    passes = {"generated": [True, True], "scored": [False, True]}
    monkeypatch.setattr(cli, "cmd_generate", lambda a: passes["generated"].pop(0))
    monkeypatch.setattr(cli, "cmd_score", lambda a: passes["scored"].pop(0))
    reports = []
    monkeypatch.setattr(cli, "cmd_report", lambda a: reports.append(1))

    cli.cmd_run_all(argparse.Namespace(sleep=0))

    assert len(reports) == 2  # a low-disk scoring stop triggered a second pass
    assert passes == {"generated": [], "scored": []}


def test_space_needed_scales_with_the_image_size(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setattr(sb, "estimate_image_gb", lambda iid: {"big": 3.0, "small": 1.0}.get(iid))
    assert sb.score_space_needed_gb("big") == pytest.approx(13.0)  # 4 x 3 GB + 1
    assert sb.score_space_needed_gb("small") == sb.MIN_FREE_GB_SCORE  # floor
    assert sb.score_space_needed_gb("unknown") == sb.MIN_FREE_GB_SCORE_UNKNOWN


# --------------------------------------------------------------------------- #
# Scoring in CI: predictions out, verdicts in
# --------------------------------------------------------------------------- #
def _results(db_session: Session, name: str, rows: list[tuple]) -> object:
    run = sb.get_or_create_run(db_session, name, [], ["rag", "oracle-file"], {})
    for iid, config, patch, resolved in rows:
        db_session.add(EvalResult(eval_run_id=run.id, instance_id=iid, repo="x/y", config=config,
                                  status="validated", patch=patch, resolved=resolved))  # fmt: skip
    db_session.commit()
    return run


def test_export_predictions_lists_every_patch_in_order(db_session: Session) -> None:
    run = _results(db_session, "exp", [
        ("b__b-2", "rag", PATCH, None),
        ("a__a-1", "oracle-file", PATCH, False),  # already scored: still exported
        ("a__a-1", "rag", None, None),  # no patch: nothing to score
    ])  # fmt: skip

    preds = sb.export_predictions(db_session, run)

    assert [(p["instance_id"], p["config"]) for p in preds] == [
        ("a__a-1", "oracle-file"),
        ("b__b-2", "rag"),
    ]
    assert preds[0]["model_name_or_path"] == "devpilot-oracle-file"
    assert preds[0]["model_patch"] == PATCH


def test_mark_patchless_resolves_only_pending_rows_without_a_patch(db_session: Session) -> None:
    rows = [("a__a-1", "rag", None, None), ("b__b-2", "rag", PATCH, None)]
    run = _results(db_session, "nop", rows)

    assert sb.mark_patchless(db_session, run) == 1
    rows = {r.instance_id: r for r in db_session.query(EvalResult).filter_by(eval_run_id=run.id)}
    assert rows["a__a-1"].resolved is False
    assert rows["a__a-1"].score_detail == {"reason": "no patch"}
    assert rows["b__b-2"].resolved is None


def test_import_scores_applies_ci_verdicts(db_session: Session) -> None:
    run = _results(db_session, "imp", [
        ("a__a-1", "rag", PATCH, None),
        ("a__a-1", "oracle-file", PATCH, True),  # real local verdict on record
        ("b__b-2", "rag", PATCH, None),  # CI didn't report it: stays pending
    ])  # fmt: skip
    harness_error = {"resolved": False, "score_detail": {"infra_failure": "harness_error"}}
    merged = {"results": [
        {"instance_id": "a__a-1", "config": "rag", "resolved": True,
         "score_detail": {"patch_applied": True, "infra_failure": None}},
        {"instance_id": "a__a-1", "config": "oracle-file", **harness_error},
    ]}  # fmt: skip

    counts = sb.import_scores(db_session, run, merged, source="github-actions run 7")

    assert counts == {"applied": 1, "kept": 1, "pending": 1}
    db_session.expire_all()
    rows = {(r.instance_id, r.config): r for r in db_session.query(EvalResult).filter_by(
        eval_run_id=run.id)}  # fmt: skip
    assert rows[("a__a-1", "rag")].resolved is True
    assert rows[("a__a-1", "rag")].score_detail["scored_by"] == "github-actions run 7"
    assert rows[("a__a-1", "oracle-file")].resolved is True  # harness error didn't overwrite it
    assert rows[("b__b-2", "rag")].resolved is None


def _result(**kw) -> EvalResult:  # noqa: ANN003
    base = dict(instance_id="a__a-1", repo="a/a", config="rag", status="validated",
                patch=PATCH, localized=True, resolved=False, score_detail={"patch_applied": True},
                error=None, llm_calls=0, prompt_tokens=0, completion_tokens=0,
                seconds=0.0)  # fmt: skip
    return EvalResult(**{**base, **kw})


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"resolved": True}, "resolved"),
        ({}, "wrong_fix"),
        ({"localized": False}, "wrong_file"),
        ({"patch": None, "status": "error", "error": "No applicable edit after 3 attempt(s): x"},
         "edit_failed"),
        ({"patch": None, "status": "review_failed"}, "agent_error"),
        ({"score_detail": {"patch_applied": False}}, "patch_not_applied"),
        ({"resolved": None, "score_detail": None}, "pending"),
        ({"score_detail": {"infra_failure": "network_unreachable"}}, "infra"),
        # The patch imported a missing package, but the regression tests ran fine:
        # the environment works, so the failure is the patch's.
        ({"score_detail": {"patch_applied": True, "infra_failure": "missing_module",
          "tests_status": {"PASS_TO_PASS": {"success": 10, "failure": 0}}}}, "wrong_fix"),
        ({"score_detail": {"patch_applied": True, "infra_failure": "missing_module",
          "tests_status": {"PASS_TO_PASS": {"success": 0, "failure": 10}}}}, "infra"),
        # The network or a broken checkout stops the run before the agent works:
        # infra wins even when no file was localized.
        ({"patch": None, "localized": False,
          "error": "`git checkout --quiet abc --` failed: fatal: reference is not a tree: abc"},
         "infra"),
        ({"patch": None, "error": "LLM request failed after 3 attempts: [Errno -3] "
          "Temporary failure in name resolution"}, "infra"),
        ({"patch": None, "localized": False, "error": "groq returned 503: overloaded"}, "infra"),
        ({"patch": None, "error": "groq returned 429: Rate limit reached on tokens per day (TPD)"},
         "infra"),
        # An oversized prompt is the agent's own failure, not the environment's.
        ({"patch": None, "error": "groq returned 413: Request too large"}, "agent_error"),
        # Edit errors quote repository code, which may contain an infra marker.
        ({"patch": None, "error": "No applicable edit after 3 attempt(s): SEARCH block not found: "
          "'raise ConnectionError(\"connection reset\")  # quota per day'"}, "edit_failed"),
    ],
)  # fmt: skip
def test_classify_outcome(fields: dict, expected: str) -> None:
    assert sb.classify_outcome(_result(**fields)) == expected


def test_summary_excludes_infra_failures_from_the_attempted_rate() -> None:
    rows = [
        _result(resolved=True),
        _result(instance_id="b__b-2"),
        _result(instance_id="c__c-3", patch=None, error="reference is not a tree: abc"),
    ]
    (summary,) = sb.summarize(rows, ["rag"])
    assert summary["outcomes"]["resolved"] == 1 and summary["outcomes"]["infra"] == 1
    assert summary["resolve_rate"] == pytest.approx(1 / 3)
    assert summary["attempted"] == 2 and summary["attempted_resolve_rate"] == 0.5


def test_prepare_checkout_rebuilds_a_cache_left_empty_by_an_interrupted_fetch(
    tmp_path: Path, monkeypatch
) -> None:  # noqa: ANN001
    from app.integrations import git_ops

    upstream = _git_repo(tmp_path, {"calculator.py": "def add(a, b):\n    return a - b\n"})
    sha = git_ops.head_commit(upstream)
    monkeypatch.setattr(sb, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(sb, "repo_url", lambda inst: upstream.as_uri())
    inst = sb.Instance("demo__calc-1", "demo/calc", sha, "issue", PATCH)

    broken = tmp_path / "cache" / "repos" / inst.instance_id
    broken.mkdir(parents=True)
    git_ops._run(["git", "init", "-q"], cwd=broken)  # fetch never happened

    repo = sb.prepare_checkout(inst)
    assert repo == broken and git_ops.head_commit(repo) == sha
    assert (repo / "calculator.py").exists()
    assert not repo.with_name(repo.name + ".partial").exists()
    assert sb.prepare_checkout(inst) == repo  # a good cache is reused as is


def test_prepare_checkout_leaves_no_cache_when_the_fetch_fails(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    from app.integrations import git_ops

    monkeypatch.setattr(sb, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(sb, "repo_url", lambda inst: (tmp_path / "missing").as_uri())
    inst = sb.Instance("demo__calc-1", "demo/calc", "a" * 40, "issue", PATCH)
    with pytest.raises(git_ops.GitError):
        sb.prepare_checkout(inst)
    assert not (tmp_path / "cache" / "repos" / inst.instance_id).exists()


def _unreachable_provider(monkeypatch):  # noqa: ANN001, ANN202
    """The real client with the network down, so the error text is the real one."""
    import httpx

    from app.integrations import llm

    def no_network(*args, **kwargs):  # noqa: ANN002, ANN003
        raise httpx.ConnectError("[Errno -3] Temporary failure in name resolution")

    monkeypatch.setattr(llm.httpx, "post", no_network)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    return llm.OpenAICompatibleProvider("key", "model", "https://llm.invalid", 1)


def test_the_providers_own_network_error_counts_as_infra(monkeypatch) -> None:  # noqa: ANN001
    from app.integrations.llm import LLMError, Message

    with pytest.raises(LLMError) as exc:
        _unreachable_provider(monkeypatch).complete([Message("user", "hi")])
    result = _result(patch=None, localized=False, error=str(exc.value))
    assert sb.classify_outcome(result) == "infra"


def test_infra_failure_stops_generation_and_is_retried_on_resume(
    tmp_path: Path, db_session: Session, auth_headers: dict, agent_deps: AgentDeps, monkeypatch
) -> None:
    from app.services.user import get_user_by_email

    owner = get_user_by_email(db_session, "owner@example.com")
    inst = _fixture_instance(tmp_path, monkeypatch)
    run = sb.get_or_create_run(db_session, "infra", [inst], ["oracle-file"], {})
    rows = db_session.query(EvalResult).filter_by(eval_run_id=run.id)

    with monkeypatch.context() as offline:
        provider = _unreachable_provider(offline)
        agent_deps.llm_factory = lambda: provider
        with pytest.raises(sb.InfraFailure, match="request failed"):
            sb.generate(db_session, agent_deps, run, [inst], owner.id, log=lambda m: None)
    assert rows.count() == 0

    agent_deps._llm = None  # resuming is a new process, with a new client
    agent_deps.llm_factory = lambda: ScriptedLLM("PLAN:\n1. fix", FIX)
    sb.generate(db_session, agent_deps, run, [inst], owner.id, log=lambda m: None)
    assert [r.status for r in rows] == ["validated"]


def test_a_failed_checkout_stops_generation_without_a_result(
    db_session: Session, auth_headers: dict, agent_deps: AgentDeps, monkeypatch
) -> None:
    from app.integrations import git_ops
    from app.services.user import get_user_by_email

    def broken(inst):  # noqa: ANN001, ANN202
        raise git_ops.GitError("`git fetch` failed: Could not resolve host")

    monkeypatch.setattr(sb, "prepare_checkout", broken)
    owner = get_user_by_email(db_session, "owner@example.com")
    inst = sb.Instance("demo__calc-1", "demo/calc", "a" * 40, "issue", PATCH)
    run = sb.get_or_create_run(db_session, "co", [inst], ["rag"], {})
    with pytest.raises(sb.InfraFailure, match="demo__calc-1"):
        sb.generate(db_session, agent_deps, run, [inst], owner.id, log=lambda m: None)
    assert db_session.query(EvalResult).filter_by(eval_run_id=run.id).count() == 0
