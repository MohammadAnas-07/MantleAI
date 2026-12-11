"""The evaluation script's question files, scoring and offline estimate. No keys, no network,
a database only for the estimate: the real run (which embeds) is only done by hand."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from tests.rag_helpers import make_rag_world

BACKEND = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"
CLICK = FIXTURES / "retrieval_questions_click.yaml"
# The public click repository at release 8.5.1; not in this repo (see the YAML header).
CLICK_REPO = Path(r"C:\Users\admin\Desktop\click-sample")


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "eval_retrieval", BACKEND / "scripts" / "eval_retrieval.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["eval_retrieval"] = module
    spec.loader.exec_module(module)
    return module


ev = load_script()


def test_the_sample_questions_still_load() -> None:
    questions = ev.load_questions(FIXTURES / "retrieval_questions.yaml")
    assert len(questions) == 20
    assert all(q.kind == "behaviour" and len(q.expected) == 1 for q in questions)


def test_the_click_questions_are_well_formed() -> None:
    questions = ev.load_questions(CLICK)
    assert len(questions) == 25
    kinds = {kind: sum(q.kind == kind for q in questions) for kind in ev.KINDS[:3]}
    assert all(n >= 5 for n in kinds.values()), kinds
    assert all(len(q.expected) == 2 for q in questions if q.kind == "two_files")
    assert all(f.startswith("src/click/") for q in questions for f in q.expected)
    assert len({q.question for q in questions}) == 25


@pytest.mark.skipif(not CLICK_REPO.is_dir(), reason="click-sample is not cloned on this machine")
def test_every_expected_click_file_exists() -> None:
    for q in ev.load_questions(CLICK):
        for path in q.expected:
            assert (CLICK_REPO / path).is_file(), (q.question, path)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("[]", "non-empty list"),
        ("- question: x\n", "expected must be"),
        ("- question: x\n  expected: a.py\n  kind: other\n", "kind must be"),
        ("- question: x\n  expected: a.py\n  weight: 2\n", "unknown keys"),
        ("- expected: a.py\n", "missing question"),
    ],
)
def test_bad_question_files_are_refused(tmp_path: Path, body: str, message: str) -> None:
    path = tmp_path / "q.yaml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        ev.load_questions(path)


def test_scoring_one_and_two_files() -> None:
    results = ["a.py", "b.py", "a.py", "c.py", "d.py", "e.py"]
    one = ev.score(results, ("c.py",))
    assert (one.recall, one.all_found, one.first_rank) == (1.0, True, 4)
    assert one.reciprocal_rank == pytest.approx(0.25)

    half = ev.score(results, ("b.py", "z.py"))
    assert (half.recall, half.all_found, half.first_rank) == (0.5, False, 2)

    both = ev.score(results, ("d.py", "a.py"))
    assert (both.recall, both.all_found, both.first_rank) == (1.0, True, 1)

    outside = ev.score(results, ("e.py",))  # rank 6: outside the top 5
    assert (outside.recall, outside.reciprocal_rank, outside.first_rank) == (0.0, 0.0, None)


def test_report_groups_by_kind() -> None:
    report = ev.Report()
    q_name = ev.Question("q1", ("a.py",), kind="name")
    q_two = ev.Question("q2", ("a.py", "b.py"), kind="two_files")
    for mode in ev.MODES:
        report.add(q_name, mode, ev.score(["a.py"], q_name.expected))
        report.add(q_two, mode, ev.score(["a.py"], q_two.expected))
    lines = report.lines()
    assert any(line.startswith("all questions (2)") for line in lines)
    assert any(line.strip().startswith("name (1)") for line in lines)
    two = next(line for line in lines if line.strip().startswith("two_files (1)"))
    assert "0.50  0.00 1.000" in two  # half the files, not all, first one at rank 1


@pytest.mark.db
async def test_estimate_comes_from_the_rag_service(session: AsyncSession) -> None:
    world = await make_rag_world(session, FIXTURES / "sample_project", name="Estimator")
    e = await ev.estimate(session, world.user_id, FIXTURES / "sample_project")
    assert e.files_to_index == 16 and e.segments_to_embed > 0 and e.tokens > 0
    assert e.model == "gemini/gemini-embedding-001" and e.cost_usd and e.cost_usd > 0


# ---- the evaluation run on a chosen project (no provider calls) -------------------------------


def outcome(ranked: list[str], *expected: str, state: str = "SCORED", **kw: object) -> object:
    q = ev.Question("q?", tuple(expected), qid=",".join(expected))
    return ev.Outcome(q, state, ranked=ranked, **kw)


def test_hit_at_rank_1_5_and_none() -> None:
    rows = [
        outcome(["a.py", "x.py"], "a.py"),
        outcome(["x.py", "y.py", "z.py", "w.py", "b.py"], "b.py"),
        outcome(["x.py", "y.py"], "c.py"),
    ]
    s = ev.summarize(rows, (1, 5, 10), 5)
    assert s["recall"] == {1: 1 / 3, 5: 2 / 3, 10: 2 / 3}
    assert s["mrr"] == pytest.approx((1 + 1 / 5 + 0) / 3)
    assert [o.question.qid for o, _ in s["misses"]] == ["c.py"]


def test_duplicate_segments_from_one_file_count_once() -> None:
    s = ev.summarize([outcome(["x.py", "x.py", "x.py", "a.py"], "a.py")], (1, 5, 10), 5)
    assert s["recall"][1] == 0 and s["recall"][5] == 1 and s["mrr"] == 0.25
    miss = ev.summarize([outcome(["x.py", "x.py", "y.py", "z.py", "w.py"], "a.py")], (5,), 5)
    assert miss["misses"][0][1] == ["x.py", "y.py", "z.py"]  # top 3 distinct files


def test_empty_result_is_a_miss_and_no_scored_question_does_not_divide_by_zero() -> None:
    s = ev.summarize([outcome([], "a.py")], (1, 5, 10), 5)
    assert s["recall"][5] == 0 and s["misses"][0][1] == []
    empty = ev.summarize([outcome([], "a.py", state="PENDING")], (1, 5, 10), 5)
    assert empty["scored"] == 0 and empty["mrr"] == 0 and empty["p50_db_s"] is None


def test_p50_times_are_separate() -> None:
    rows = [outcome(["a.py"], "a.py", embed_s=e, db_s=d) for e, d in ((1, 5), (2, 6), (9, 7))]
    s = ev.summarize(rows, (5,), 5)
    assert (s["p50_embed_s"], s["p50_db_s"]) == (2, 6)


def write(tmp_path: Path, text: str, name: str = "q.yaml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_question_file_accepts_yaml_and_json(tmp_path: Path) -> None:
    yaml_q = ev.load_questions(
        write(tmp_path, "- {id: a, question: Why, expected_files: [x/y.py]}")
    )
    json_q = ev.load_questions(
        write(tmp_path, '[{"id": "a", "question": "Why", "expected_files": ["x/y.py"]}]', "q.json")
    )
    assert yaml_q == json_q and yaml_q[0].expected == ("x/y.py",)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (
            "- {id: a, question: Q, expected_files: [a.py]}\n"
            "- {id: a, question: R, expected_files: [b.py]}",
            "duplicate id",
        ),
        ("- {id: a, question: Q, expected_files: []}", "expected"),
        ("- {id: a, question: Q, expected_files: [a, b, c, d]}", "at most 3"),
        ("- {id: a, question: Q, expected_files: ['/etc/passwd']}", "relative"),
        ("- {id: a, question: Q, expected_files: ['C:\\\\src\\\\a.py']}", "relative"),
        ("- {id: a, question: Q, expected_files: ['../a.py']}", "relative"),
        ("- {id: a, question: '', expected_files: [a.py]}", "question"),
    ],
)
def test_question_file_rejects_bad_entries(tmp_path: Path, body: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        ev.load_questions(write(tmp_path, body))


def test_windows_style_expected_paths_become_posix(tmp_path: Path) -> None:
    q = ev.load_questions(
        write(tmp_path, "- {id: a, question: Q, expected_files: ['src\\app\\a.py']}")
    )
    assert q[0].expected == ("src/app/a.py",)


def test_the_draft_question_file_is_valid() -> None:
    questions = ev.load_questions(BACKEND.parent / "docs" / "eval-questions-fixitbro.yaml")
    assert len(questions) == 25 and all(q.qid for q in questions)


def test_pending_and_invalid_are_not_misses(tmp_path: Path) -> None:
    (tmp_path / "gone.py").write_text("x", encoding="utf-8")
    docs = {
        "ok.py": ("indexed", None),
        "uv.lock": ("skipped", "lock_file"),
        "late.py": ("", None),  # on disk, not in the index yet
    }
    (tmp_path / "late.py").write_text("x", encoding="utf-8")

    def state(path: str) -> str:
        return ev.classify(ev.Question("q", (path,)), docs, tmp_path)[0]

    assert state("ok.py") == "SCORED"
    assert state("uv.lock") == "INVALID"
    assert state("late.py") == "PENDING"
    assert state("nowhere.py") == "INVALID"  # not on disk at all
    both = ev.classify(ev.Question("q", ("ok.py", "late.py")), docs, tmp_path)
    assert both[0] == "PENDING"  # one file not indexed yet: wait, do not score
    rows = [outcome([], "late.py", state="PENDING"), outcome([], "uv.lock", state="INVALID")]
    s = ev.summarize(rows, (5,), 5)
    assert s["scored"] == 0 and s["misses"] == []


def test_error_share_over_20_percent_stops_the_run() -> None:
    ok = [outcome(["a.py"], "a.py") for _ in range(8)]
    bad = lambda text: outcome([], "a.py", state="ERROR", detail=text)  # noqa: E731
    assert ev.error_exit_message(ok + [bad("rate_limited: slow")] * 2) is None  # exactly 20%
    message = ev.error_exit_message(ok + [bad("quota_exhausted: daily limit")] * 3)
    assert message and "no report was written" in message and "quota" in message
    other = ev.error_exit_message(ok[:2] + [bad("auth_failed: no")] * 2)
    assert other and "quota" not in other


def test_report_content_and_no_secrets() -> None:
    rows = [
        outcome(["a.py"], "a.py"),
        outcome(["x.py", "y.py"], "b.py"),
        outcome([], "p.py", state="PENDING", detail="p.py not indexed yet"),
        outcome([], "uv.lock", state="INVALID", detail="uv.lock skipped: lock_file"),
        outcome([], "e.py", state="ERROR", detail="rate_limited: slow down"),
    ]
    meta = {
        "project": "Demo", "date": "2026-01-02", "k": 5, "target_commit": "abc123",
        "mantle_commit": "def456", "model": "gemini/gemini-embedding-001", "segments": 42,
    }  # fmt: skip
    text = ev.render_report(meta, rows, (1, 5, 10))
    for needle in (
        "Demo", "2026-01-02", "abc123", "gemini/gemini-embedding-001", "Segments in the index: 42",
        "k: 5", "Valid questions scored: 2 of 5", "recall@1: 0.500", "recall@10: 0.500",
        "MRR", "p50 database search time", "p50 embedding call time",
        "expected b.py; got x.py, y.py", "## PENDING", "## INVALID", "## ERROR",
    ):  # fmt: skip
        assert needle in text, needle
    assert "key" not in text.lower().replace("keys", "")


async def test_search_run_scores_through_the_apps_own_search(
    session: AsyncSession, tmp_path: Path
) -> None:
    """Index the sample project with fake embeddings, then ask it through `rag.search`, the
    function the script calls; the status of each document drives PENDING/INVALID."""
    from app.modules.rag import service as rag
    from tests.rag_helpers import copy_fixture, fast_settings, index_once  # noqa: F401

    root = copy_fixture(tmp_path)
    world = await make_rag_world(session, root, name="Evaluator")
    run = await index_once(session, world)
    assert run.status == "succeeded"
    page = await rag.list_documents(session, world.user_id, world.project_id, limit=500)
    docs = {d.path: (str(d.status), d.skip_reason) for d in page.items}
    indexed = next(p for p, (s, _) in docs.items() if s == "indexed")
    assert ev.classify(ev.Question("q", (indexed,)), docs, root)[0] == "SCORED"
    result = await rag.search(session, world.gateway, world.user_id, world.project_id, "sample")
    ranked = [b.path for b in result.blocks]
    assert ev.score(ranked, tuple(ranked[:1])).first_rank == 1
