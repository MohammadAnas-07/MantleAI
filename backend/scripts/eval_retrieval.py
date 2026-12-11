"""Retrieval evaluation with a REAL embedding model. Not part of pytest.

Indexes a folder with your embedding model (your setting, else DEFAULT_EMBEDDING_MODEL), asks
the questions in a YAML file, and prints recall@5 and MRR for vector-only, text-only and hybrid
search, overall and per kind of question. Defaults: the sample project in tests/fixtures and
its 20 questions.

Indexing and every question make real, paid embedding calls with the key you saved in Mantle
(text-only search needs no call). The folder's text goes to your embedding provider.
`--estimate-only` makes no call at all: it reads the folder the way indexing would and prints
the segments, tokens and cost (it needs the database and the saved key, nothing is kept).

Run from backend/ with the venv active, after `alembic upgrade head` and
`python -m app.db.seed`, with a key saved for the embedding model's provider:

    python scripts/eval_retrieval.py
    python scripts/eval_retrieval.py --project-path C:\\code\\repo --questions questions.yaml
    python scripts/eval_retrieval.py --project-path C:\\code\\repo --estimate-only
    python scripts/eval_retrieval.py --project <id> --questions q.yaml --k 5
        # the app's own search on an indexed project; recall@1/5/10, MRR, p50 times, report file
        # (see docs/evaluation.md). The runs above index a folder and compare the search modes.

Questions file: a list of
    - question: How are passwords hashed?
      kind: behaviour | name | two_files     (optional, default "behaviour")
      expected: path/relative/to/root.py     (or a list of paths)
      verify: true                           (optional: the expected answer needs a check)

Scores per question, for the top 5 results:
  recall@5   share of the expected files found (1 or 0 for one file, 0.5 if one of two)
  all@5      1 when every expected file is found
  MRR        1 / rank of the first expected file found
"""

import argparse
import asyncio
import re
import statistics
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.modules.rag.service import Estimate  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]
SAMPLE = BACKEND / "tests" / "fixtures" / "sample_project"
QUESTIONS = BACKEND / "tests" / "fixtures" / "retrieval_questions.yaml"
K = 5
MODES = ("vector", "text", "hybrid")
KINDS = ("behaviour", "name", "two_files", "lookup", "where", "concept")


# ---- questions and scoring (pure, tested in tests/test_eval_retrieval.py) ------------------


@dataclass(frozen=True)
class Question:
    question: str
    expected: tuple[str, ...]
    kind: str = "behaviour"
    verify: bool = False
    qid: str = ""
    note: str = ""


def clean_path(raw: str, number: int) -> str:
    """A relative POSIX path: backslashes become slashes; absolute paths and `..` are refused."""
    path = raw.strip().replace("\\", "/")
    if path.startswith("/") or re.match(r"[A-Za-z]:", path) or ".." in path.split("/"):
        raise ValueError(f"question {number}: expected file must be a relative path: {raw!r}")
    return path.removeprefix("./")


def load_questions(path: Path) -> list[Question]:
    """Read and check a questions file (YAML or JSON; JSON is valid YAML). Raises ValueError
    naming the bad entry. Keys: question, expected_files (or `expected`; 1 to 3 paths), and
    optionally id, note, kind, verify. Ids, when given, are unique."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"{path}: expected a non-empty list of questions")
    out: list[Question] = []
    for number, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"question {number}: expected a mapping")
        known = {"question", "expected", "expected_files", "kind", "verify", "id", "note"}
        unknown = set(item) - known
        if unknown:
            raise ValueError(f"question {number}: unknown keys {sorted(unknown)}")
        expected = item.get("expected_files", item.get("expected"))
        files = (expected,) if isinstance(expected, str) else tuple(expected or ())
        if not isinstance(item.get("question"), str) or not item["question"].strip():
            raise ValueError(f"question {number}: missing question text")
        if not files or not all(isinstance(f, str) and f for f in files):
            raise ValueError(f"question {number}: expected must be a path or a list of paths")
        files = tuple(clean_path(f, number) for f in files)
        if len(files) > 3:
            raise ValueError(f"question {number}: expected_files has at most 3 paths")
        kind = item.get("kind", "behaviour")
        if kind not in KINDS:
            raise ValueError(f"question {number}: kind must be one of {KINDS}")
        qid = str(item.get("id", "")).strip()
        if "id" in item and not qid:
            raise ValueError(f"question {number}: id is empty")
        if qid and any(q.qid == qid for q in out):
            raise ValueError(f"question {number}: duplicate id {qid!r}")
        note = str(item.get("note", "")).strip()
        text = item["question"].strip()
        out.append(Question(text, files, kind, bool(item.get("verify")), qid, note))
    return out


@dataclass
class Score:
    recall: float  # share of expected files in the top K
    all_found: bool
    reciprocal_rank: float
    first_rank: int | None


def score(result_paths: list[str], expected: tuple[str, ...], k: int = K) -> Score:
    """Score one question from the paths of the results, best first. A file counts at the
    rank of its first result."""
    top = result_paths[:k]
    ranks = [top.index(path) + 1 for path in expected if path in top]
    first = min(ranks) if ranks else None
    return Score(
        recall=len(ranks) / len(expected),
        all_found=len(ranks) == len(expected),
        reciprocal_rank=1 / first if first else 0.0,
        first_rank=first,
    )


@dataclass
class Totals:
    count: int = 0
    recall: float = 0.0
    all_found: int = 0
    reciprocal_ranks: float = 0.0

    def add(self, s: Score) -> None:
        self.count += 1
        self.recall += s.recall
        self.all_found += int(s.all_found)
        self.reciprocal_ranks += s.reciprocal_rank

    def row(self) -> tuple[float, float, float]:
        n = self.count or 1
        return self.recall / n, self.all_found / n, self.reciprocal_ranks / n


@dataclass
class Report:
    overall: dict[str, Totals] = field(default_factory=lambda: {m: Totals() for m in MODES})
    by_kind: dict[str, dict[str, Totals]] = field(default_factory=dict)

    def add(self, question: Question, mode: str, s: Score) -> None:
        self.overall[mode].add(s)
        kind = self.by_kind.setdefault(question.kind, {m: Totals() for m in MODES})
        kind[mode].add(s)

    def lines(self) -> list[str]:
        out = [f"{'':24}" + "".join(f"{m:>22}" for m in MODES)]
        out.append(f"{'':24}" + "".join(f"{'recall  all   MRR':>22}" for _ in MODES))
        groups = [("all questions", self.overall)]
        groups += [(f"  {kind}", self.by_kind[kind]) for kind in KINDS if kind in self.by_kind]
        for name, totals in groups:
            count = next(iter(totals.values())).count
            cells = "".join("{:>10.2f}{:>6.2f}{:>6.3f}".format(*totals[m].row()) for m in MODES)
            out.append(f"{f'{name} ({count})':24}{cells}")
        return out


# ---- the app-search evaluation: states, metrics, report (pure, tested) ----------------------

SCORED, PENDING, INVALID, ERROR = "SCORED", "PENDING", "INVALID", "ERROR"
MAX_ERROR_SHARE = 0.2
DocStates = dict[str, tuple[str, str | None]]  # path -> (document status, skip reason)


@dataclass
class Outcome:
    question: Question
    state: str
    detail: str = ""  # why PENDING, INVALID or ERROR
    ranked: list[str] = field(default_factory=list)  # file of each returned segment, best first
    embed_s: float = 0.0
    db_s: float = 0.0


def classify(q: Question, docs: DocStates, root: Path | None) -> tuple[str, str]:
    """SCORED only when every expected file is indexed. A file skipped by the indexing rules
    makes the question INVALID; a file not indexed yet makes it PENDING. Neither is a miss."""
    invalid: list[str] = []
    pending: list[str] = []
    for path in q.expected:
        status, reason = docs.get(path, ("", None))
        if status == "indexed":
            continue
        if status == "skipped":
            invalid.append(f"{path} skipped: {reason}")
        elif not status and root is not None and not (root / path).is_file():
            invalid.append(f"{path} not found in the project folder")
        else:
            pending.append(f"{path} not indexed yet")
    if invalid:
        return INVALID, "; ".join(invalid)
    if pending:
        return PENDING, "; ".join(pending)
    return SCORED, ""


def summarize(outcomes: list[Outcome], ks: tuple[int, ...], k: int) -> dict[str, Any]:
    """recall@each k (a hit is any returned segment from an expected file), MRR over the
    largest k, the misses at `k` with their top 3 files, and p50 of the two timings."""
    scored = [o for o in outcomes if o.state == SCORED]
    n = len(scored) or 1
    best = max(ks)
    ranks = [score(o.ranked, o.question.expected, best) for o in scored]
    missed = [
        o for o, s in zip(scored, ranks, strict=True) if s.first_rank is None or s.first_rank > k
    ]
    return {
        "scored": len(scored),
        "recall": {c: sum(1 for s in ranks if s.first_rank and s.first_rank <= c) / n for c in ks},
        "mrr": sum(s.reciprocal_rank for s in ranks) / n,
        "misses": [(o, list(dict.fromkeys(o.ranked))[:3]) for o in missed],
        "p50_db_s": statistics.median(o.db_s for o in scored) if scored else None,
        "p50_embed_s": statistics.median(o.embed_s for o in scored) if scored else None,
    }


def render_report(meta: dict[str, Any], outcomes: list[Outcome], ks: tuple[int, ...]) -> str:
    """The report file (Markdown). Holds no key or provider response, only paths and numbers."""
    k = meta["k"]
    s = summarize(outcomes, ks, k)
    count = {st: sum(o.state == st for o in outcomes) for st in (SCORED, PENDING, INVALID, ERROR)}

    def secs(value: float | None) -> str:
        return "n/a" if value is None else f"{value * 1000:.0f} ms"

    lines = [
        f"# Retrieval evaluation: {meta['project']}",
        "",
        f"- Date: {meta['date']}",
        f"- Target repository commit: {meta['target_commit']}",
        f"- Mantle commit: {meta['mantle_commit']}",
        f"- Embedding model: {meta['model']}",
        f"- Segments in the index: {meta['segments']}",
        f"- k: {k} (also reported at {', '.join(str(c) for c in ks if c != k)})",
        f"- Valid questions scored: {s['scored']} of {len(outcomes)}"
        f" (pending {count[PENDING]}, invalid {count[INVALID]}, error {count[ERROR]})",
        "",
        "## Scores",
        "",
        *(f"- recall@{c}: {s['recall'][c]:.3f}" for c in ks),
        f"- MRR (cutoff {max(ks)}): {s['mrr']:.3f}",
        f"- p50 database search time: {secs(s['p50_db_s'])}",
        f"- p50 embedding call time: {secs(s['p50_embed_s'])}",
        "",
        f"## Misses at k={k} (top 3 files returned)",
        "",
    ]
    for o, top in s["misses"]:
        lines.append(
            f"- {o.question.qid or o.question.question}: expected {', '.join(o.question.expected)};"
            f" got {', '.join(top) or 'nothing'}"
        )
    if not s["misses"]:
        lines.append("- none")
    for state in (PENDING, INVALID, ERROR):
        rows = [o for o in outcomes if o.state == state]
        if rows:
            lines += ["", f"## {state} (not in the score)", ""]
            lines += [f"- {o.question.qid or o.question.question}: {o.detail}" for o in rows]
    return "\n".join(lines) + "\n"


def error_exit_message(outcomes: list[Outcome]) -> str | None:
    """A message when more than 20 percent of the answerable questions hit a provider error."""
    answerable = [o for o in outcomes if o.state in (SCORED, ERROR)]
    errors = [o for o in answerable if o.state == ERROR]
    if not errors or len(errors) <= MAX_ERROR_SHARE * len(answerable):
        return None
    why = "the daily embedding quota is used up; run again after it resets. "
    quota = any("quota_exhausted" in o.detail for o in errors)
    return (
        f"{len(errors)} of {len(answerable)} questions failed with a provider error, "
        f"so no report was written. {why if quota else ''}First error: {errors[0].detail}"
    )


# ---- estimate without any model call -------------------------------------------------------


async def estimate(session: AsyncSession, user_id: uuid.UUID, root: Path) -> Estimate:
    """What indexing `root` would do and cost, from the same code that plans a real run. Needs
    the database and a key saved for the embedding provider; makes no model call. The project it
    makes to ask is rolled back with the session, so nothing is kept."""
    from app.modules.projects.service import create_project
    from app.modules.rag import service as rag

    project = await create_project(session, user_id, f"Retrieval eval: {root.name}", None)
    await rag.set_source(session, user_id, project.id, str(root))
    return await rag.estimate_index(session, user_id, project.id)


# ---- the real run --------------------------------------------------------------------------


async def default_user() -> uuid.UUID:
    from app.core.repositories import UserRepository
    from app.db.session import SessionLocal

    async with SessionLocal() as session:
        user = await UserRepository(session).get_default()
        if user is None:
            raise SystemExit("Run `python -m app.db.seed` first.")
        return user.id


async def index_folder(user_id: uuid.UUID, root: Path) -> uuid.UUID:
    from app.db.session import SessionLocal
    from app.modules.llm.service import get_gateway
    from app.modules.projects.service import create_project
    from app.modules.rag import service as rag

    async with SessionLocal() as session:
        project = await create_project(session, user_id, f"Retrieval eval: {root.name}", None)
        await rag.set_source(session, user_id, project.id, str(root))
        # force: running this script is the request; --estimate-only shows the cost beforehand.
        run = await rag.start_index(session, user_id, project.id, force=True)
        await session.commit()
        print(f"Indexing {root} into project {project.id} ...")
    await rag.run_index_job(SessionLocal, get_gateway(), user_id, run.id)
    async with SessionLocal() as session:
        run = await rag.get_run(session, user_id, run.id)
        print(
            f"  run {run.status}: {run.files_indexed} files, {run.chunks_created} segments, "
            f"~{run.tokens} tokens, ~${run.cost_estimate_usd}"
        )
        if run.status != "succeeded":
            raise SystemExit(f"Indexing failed: {run.error}")
    return project.id


async def evaluate(user_id: uuid.UUID, project_id: uuid.UUID, questions: list[Question]) -> None:
    from app.db.session import SessionLocal
    from app.modules.llm.service import UsageLinks, UsageTrigger, get_embedding_model, get_gateway
    from app.modules.rag.search import hybrid_search

    gateway = get_gateway()
    report = Report()
    print(f"\n{'#':>3} {'kind':10} {'question':52} " + " ".join(f"{m:>7}" for m in MODES))
    for number, q in enumerate(questions, start=1):
        async with SessionLocal() as session:
            model = await get_embedding_model(session, user_id)
            [vector] = await gateway.embed(
                session, user_id, model.id, [q.question], trigger=UsageTrigger.USER,
                links=UsageLinks(project_id=project_id), input_type="query",
            )  # fmt: skip
            cells = []
            for mode in MODES:
                blocks = await hybrid_search(
                    session, user_id, project_id, model=model.litellm_model, vector=vector,
                    query=q.question, top_k=K, candidates=settings.retrieval_candidates,
                    rrf_k=settings.retrieval_rrf_k, mode=mode,
                )  # fmt: skip
                s = score([b.path for b in blocks], q.expected)
                report.add(q, mode, s)
                found = f"{round(s.recall * len(q.expected))}/{len(q.expected)}"
                cells.append(f"{(str(s.first_rank) if s.first_rank else '-')}:{found}")
            await session.commit()
        flag = " (verify)" if q.verify else ""
        print(f"{number:>3} {q.kind:10} {(q.question + flag)[:52]:52} "
              + " ".join(f"{c:>7}" for c in cells))  # fmt: skip
        await asyncio.sleep(settings.embed_batch_delay_seconds)

    print(
        "\nEach cell above: rank of the first expected file : expected files found in the top 5.\n"
    )
    for line in report.lines():
        print(line)


class TimedGateway:
    """Wraps the gateway so the embedding call can be timed apart from the database search,
    while the app's own `rag.search` runs unchanged."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.embed_s = 0.0

    async def embed(self, *args: Any, **kwargs: Any) -> Any:
        start = time.perf_counter()
        try:
            return await self._inner.embed(*args, **kwargs)
        finally:
            self.embed_s += time.perf_counter() - start

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def git_commit(folder: Path | None) -> str:
    if folder is None:
        return "unknown"
    try:
        run = subprocess.run(
            ["git", "-C", str(folder), "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10, check=False,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return run.stdout.strip() or "unknown"


async def document_states(user_id: uuid.UUID, project_id: uuid.UUID) -> DocStates:
    from app.db.session import SessionLocal
    from app.modules.rag import service as rag

    states: DocStates = {}
    async with SessionLocal() as session:
        offset = 0
        while True:
            page = await rag.list_documents(session, user_id, project_id, limit=500, offset=offset)
            for d in page.items:
                states[d.path] = (str(d.status), d.skip_reason)
            offset += 500
            if offset >= page.total:
                return states


async def run_eval(
    user_id: uuid.UUID, project_id: uuid.UUID, questions: list[Question], k: int, report: Path
) -> None:
    """Ask each question through `rag.search` (what the app uses), score it, write the report.
    The index checks (indexed, PENDING, INVALID) run now, not when the questions were written."""
    from sqlalchemy import func, select

    from app.db.session import SessionLocal
    from app.modules.llm.service import LLMError, get_embedding_model, get_gateway
    from app.modules.projects.service import get_project
    from app.modules.rag import service as rag
    from app.modules.rag.models import Chunk

    ks = tuple(sorted({1, 5, 10, k}))
    async with SessionLocal() as session:
        project = await get_project(session, user_id, project_id)
        model = await get_embedding_model(session, user_id)
        status = await rag.index_status(session, user_id, project_id)
        segments = await session.scalar(
            select(func.count()).select_from(Chunk).where(
                Chunk.user_id == user_id, Chunk.project_id == project_id,
                Chunk.embedding_model == model.litellm_model,
            )
        )  # fmt: skip
    docs = await document_states(user_id, project_id)
    root = Path(status.root_path) if status.root_path else None
    gateway = TimedGateway(get_gateway())
    outcomes: list[Outcome] = []
    for q in questions:
        state, detail = classify(q, docs, root)
        outcome = Outcome(q, state, detail)
        outcomes.append(outcome)
        if state != SCORED:
            continue
        gateway.embed_s = 0.0
        start = time.perf_counter()
        async with SessionLocal() as session:
            try:
                result = await rag.search(
                    session, cast(Any, gateway), user_id, project_id, q.question,
                    top_k=max(ks), mode="hybrid",
                )  # fmt: skip
                outcome.ranked = [b.path for b in result.blocks]
            except LLMError as exc:
                outcome.state, outcome.detail = ERROR, f"{exc.code}: {exc.message}"
            await session.commit()  # keeps the usage row of the query embedding
        total = time.perf_counter() - start
        outcome.embed_s = gateway.embed_s
        outcome.db_s = max(total - gateway.embed_s, 0.0)
        await asyncio.sleep(settings.embed_batch_delay_seconds)

    if message := error_exit_message(outcomes):
        raise SystemExit(message)
    meta = {
        "project": project.name, "date": datetime.now(UTC).date().isoformat(), "k": k,
        "target_commit": git_commit(root), "mantle_commit": git_commit(BACKEND),
        "model": model.litellm_model, "segments": int(segments or 0),
    }  # fmt: skip
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(render_report(meta, outcomes, ks), encoding="utf-8")
    s = summarize(outcomes, ks, k)
    print(f"{s['scored']} questions scored. " + ", ".join(
        f"recall@{c} {s['recall'][c]:.3f}" for c in ks) + f", MRR {s['mrr']:.3f}")  # fmt: skip
    print(f"Report: {report}")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-path", type=Path, default=SAMPLE, help="folder to index")
    parser.add_argument("--questions", type=Path, default=QUESTIONS, help="questions YAML")
    parser.add_argument(
        "--project", "--project-id", dest="project_id", type=uuid.UUID,
        help="evaluate an already indexed project through the app's search; writes a report",
    )  # fmt: skip
    parser.add_argument("--k", type=int, default=5, help="main cutoff (1, 5 and 10 also shown)")
    parser.add_argument("--report", type=Path, help="report file (default docs/eval-reports/)")
    parser.add_argument(
        "--estimate-only", action="store_true", help="count tokens and cost; no model call"
    )
    args = parser.parse_args()
    if not 1 <= args.k <= 50:
        raise SystemExit("--k must be between 1 and 50")
    root = args.project_path.resolve()
    questions = load_questions(args.questions)
    missing = [f for q in questions for f in q.expected if not (root / f).is_file()]
    if missing and not args.project_id:
        raise SystemExit(f"Expected files not found under {root}: {missing[:5]}")

    if args.estimate_only:
        from app.db.session import SessionLocal, engine

        try:
            user_id = await default_user()
            async with SessionLocal() as session:
                e = await estimate(session, user_id, root)
        finally:
            await engine.dispose()
        print(
            f"{root}: {e.files_to_index} files, {e.segments_to_embed} segments, ~{e.tokens} tokens"
        )
        print(f"Indexing cost with {e.model} ({e.provider}): about ${e.cost_usd}")
        print(f"Questions: {len(questions)} query embeddings (a few tokens each)")
        for reason, info in e.skip_report.items():
            print(f"  skipped {reason}: {info['count']} (e.g. {', '.join(info['examples'][:2])})")
        return

    from app.core.errors import AppError
    from app.db.session import engine

    try:
        user_id = await default_user()
        if args.project_id:
            report = args.report or (
                BACKEND.parent / "docs" / "eval-reports"
                / f"{datetime.now(UTC).date().isoformat()}-{args.project_id}.md"
            )  # fmt: skip
            await run_eval(user_id, args.project_id, questions, args.k, report)
            return
        project_id = await index_folder(user_id, root)
        await evaluate(user_id, project_id, questions)
        print(f"\nProject id (reuse with --project): {project_id}")
    except AppError as exc:  # LLMError and NotIndexed are both AppErrors
        raise SystemExit(f"Failed: {exc.code} ({exc.message})") from None
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
