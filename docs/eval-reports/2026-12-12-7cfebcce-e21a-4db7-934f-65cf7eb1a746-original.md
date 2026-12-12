# Retrieval evaluation: fixitbro

- Date: 2026-12-12
- Target repository commit: d4850e48cac6cd5fe1edcda9361317207f5b6dca
- Mantle commit: 3e5561dfab65c6f24b57db8fce960dfae850bcf9
- Embedding model: gemini/gemini-embedding-001
- Segments in the index: 1370
- k: 5 (also reported at 1, 10)
- Valid questions scored: 24 of 25 (pending 0, invalid 1, error 0)

## Scores

- recall@1: 0.417
- recall@5: 0.750
- recall@10: 0.917
- MRR (cutoff 10): 0.571
- p50 database search time: 193 ms
- p50 embedding call time: 588 ms

## Misses at k=5 (top 3 files returned)

- q01: expected packages/core/src/fixer/safety.ts; got packages/core/src/fixer/engine.ts, docs/rules.md, packages/mcp-server/src/fixTools.ts
- q02: expected packages/core/src/store/retention.ts; got docs/database.md, docs/architecture.md, packages/core/src/store/retention.test.ts
- q17: expected packages/core/src/files/paths.ts; got packages/core/src/files/fileReader.ts, packages/core/src/fixer/safety.ts, packages/core/src/files/windowsPaths.test.ts
- q19: expected packages/core/src/scanners/headers.ts; got packages/core/src/scanners/browserSecrets.ts, packages/core/src/scanners/projectSecrets.test.ts, packages/core/src/scanners/pageScanners.test.ts
- q21: expected packages/core/src/fixer/history.ts; got apps/dashboard/src/lib/fixes.test.ts, packages/mcp-server/src/fixTools.ts, packages/core/src/fixer/engine.test.ts
- q22: expected packages/core/src/browser/reach.ts; got packages/core/src/scanners/snapshot.ts, packages/core/src/scanners/prodRisk.ts, packages/mcp-server/src/setup/detect.test.ts

## INVALID (not in the score)

- q10: packages/shared/src/redact.ts skipped: possible secret
