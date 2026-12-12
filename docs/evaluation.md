# Retrieval evaluation

How good is Mantle's code search on a real project? This page says how we measure it, what
the question file looks like, the command, and what the number can and cannot tell you.

## Method

1. Index the target repository in Mantle (a project with a source folder).
2. Write 1 to 3 expected files per question, by reading the repository directly, not by using
   Mantle's search (that would be circular).
3. For each question, `scripts/eval_retrieval.py` calls `rag.search`, the same function the
   app's search endpoint uses (hybrid mode, the current embedding model). It does not change
   the search or the context code.
4. A question is a **hit** at *k* when any returned segment is from an expected file. The
   returned blocks are those the app returns, so touching segments of one file are merged.
5. The script writes a report file and prints the scores.

Metrics: recall@1, recall@5, recall@10 (and recall@k for `--k`), MRR (mean of 1 / rank of the
first hit, cutoff 10 or `--k` if larger), every miss at k with the top 3 files returned, and
two separate p50 times: database search, and the embedding call for the query.

If the numbers are poor, we record them. We do not tune the search to fit this question set.

## Question file

YAML or JSON, a list of entries:

| Key | Needed | Meaning |
| --- | --- | --- |
| `id` | no | Unique name, shown in the report |
| `question` | yes | The question text |
| `expected_files` | yes | 1 to 3 paths relative to the project root; `/` or `\` accepted |
| `note` | no | Free text for the author |
| `kind` | no | `lookup`, `where`, `concept` (also the older `behaviour`, `name`, `two_files`) |

Refused when loading: duplicate ids, empty `expected_files`, more than 3 files, absolute paths
(`/x`, `C:\x`) and `..`.

The draft set for the first target is `docs/eval-questions-fixitbro.yaml` (25 questions).

A second file, `docs/eval-questions-fixitbro-paraphrased.yaml` (15 questions, ids `p01` to `p15`),
rewrites 15 of those questions in plain words that avoid the code's names and the original
wording, with the same expected files. Run the script twice, once per question file, and
compare recall. The paraphrases are author-made too, so they carry the same bias.

## Status of a question at run time

The script checks the index when it runs, not when the questions were written.

- **SCORED**: every expected file is indexed.
- **PENDING**: an expected file is not indexed yet (an index run is still going or was
  stopped). Run again after indexing finishes.
- **INVALID**: an expected file is skipped by the indexing rules (binary, lock file, possible
  secret, sensitive name) or is not in the project folder. Fix the question.
- **ERROR**: the provider failed on that question (for example a rate limit).

Only SCORED questions count. PENDING, INVALID and ERROR are never counted as misses. If more
than 20 percent of the questions that could be answered end in ERROR, the script stops, writes
no report and says why, naming the daily quota when that is the cause.

## Command

From `backend` with the virtual environment active, the database up, and the project fully
indexed:

```powershell
python scripts/eval_retrieval.py --project <project-id> --questions ..\docs\eval-questions-fixitbro.yaml --project-path C:\Users\admin\Desktop\fixitbro-eval --k 5
```

`--project-path` is used only to read the repository's commit. The report goes to
`docs/eval-reports/<date>-<project-id>.md` (or `--report`). It lists project, segment count,
embedding model, k, valid question count, repository and Mantle commits, and date. It never
holds a key.

The run makes one embedding call per question (25 short queries). It is a user-started
action, and each call is logged in the usage table like any other.

## Limits

- The questions are author-made. The author knows the code, so they may match its wording.
- One project, one language mix, one embedding model.
- 25 questions is small: one question moves recall by 4 points. Do not read small differences.
- A hit means the right file was returned, not that the answer in it was used well.

## Results

Both runs: 2026-12-12, project fixitbro, target repository commit
`d4850e48cac6cd5fe1edcda9361317207f5b6dca`, Mantle commit
`3e5561dfab65c6f24b57db8fce960dfae850bcf9`, embedding model `gemini/gemini-embedding-001`,
1370 segments in the index, k = 5. Numbers are copied from the report files in
`docs/eval-reports/`.

| | Original (`...-original.md`) | Paraphrased (`...-paraphrased.md`) |
| --- | --- | --- |
| Valid questions scored | 24 of 25 | 15 of 15 |
| recall@1 | 0.417 | 0.133 |
| recall@5 | 0.750 | 0.467 |
| recall@10 | 0.917 | 0.733 |
| MRR (cutoff 10) | 0.571 | 0.301 |
| p50 database search time | 193 ms | 176 ms |
| p50 embedding call time | 588 ms | 708 ms |

INVALID in the original run: q10 (`packages/shared/src/redact.ts`), skipped by the indexing
rules: possible secret. It is not in the score. The paraphrased set has no INVALID question.

### Original wording against paraphrase

The paraphrased file rewrites 15 of the 25 original questions: q01-q06, q11, q12, q14, q15,
q18, q21, q22, q24, q25 (matched by expected file; p02 and p03 both map to the two questions
for `retention.ts`, q02 and q03). Looking only at those 15:

- recall@5 in the original wording: 11 of 15 = 0.733 (misses q01, q02, q21, q22).
- recall@5 in the paraphrased wording: 7 of 15 = 0.467.
- Worse: 5 (p04, p05, p07, p10, p14). Better: 1 (p02). Same: 9 (p01, p12, p13 missed in both;
  p03, p06, p08, p09, p11, p15 hit in both).

With 15 questions, one question is 6.7 points. N is small and the difference is not strong
evidence. It fits the idea that the questions in the original wording shared words with the code,
but it does not prove it.

### What ranks above the expected file

Counting misses at k = 5 that have a test file (`*.test.ts`, `*.integration.test.ts`) or a docs
file (`docs/*.md`) among the listed top 3 files:

- Original: 6 of 6 misses (q01, q02, q17, q19, q21, q22).
- Paraphrased: 8 of 8 misses (p01, p04, p05, p07, p10, p12, p13, p14).

Test and docs files often rank above the source file. A test file of the expected file itself
(for example `rename.test.ts` for `rename.ts`, or `retention.test.ts` for `retention.ts`) counts
as a miss, so the recall here is strict: a person who got that test file would probably find the
source. Only the top 3 files of each miss are listed, so this is not a count over all returned
files.

### Limits of these results

Author-made questions, one project, small N (24 and 15), and ranks are counted on merged blocks
(touching segments of one file are merged before ranking). Nothing was tuned to these results.