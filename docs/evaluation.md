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

None yet. A real run has not been made.
