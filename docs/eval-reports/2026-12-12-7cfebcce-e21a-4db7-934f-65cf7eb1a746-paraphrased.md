# Retrieval evaluation: fixitbro

- Date: 2026-12-12
- Target repository commit: d4850e48cac6cd5fe1edcda9361317207f5b6dca
- Mantle commit: 3e5561dfab65c6f24b57db8fce960dfae850bcf9
- Embedding model: gemini/gemini-embedding-001
- Segments in the index: 1370
- k: 5 (also reported at 1, 10)
- Valid questions scored: 15 of 15 (pending 0, invalid 0, error 0)

## Scores

- recall@1: 0.133
- recall@5: 0.467
- recall@10: 0.733
- MRR (cutoff 10): 0.301
- p50 database search time: 176 ms
- p50 embedding call time: 708 ms

## Misses at k=5 (top 3 files returned)

- p01: expected packages/core/src/fixer/safety.ts; got packages/mcp-server/src/dashboard/server.ts, packages/mcp-server/src/compact.ts, packages/mcp-server/src/tools.integration.test.ts
- p04: expected packages/core/src/store/jsonStore.ts; got packages/mcp-server/src/dashboard/server.ts, docs/database.md, packages/mcp-server/src/fixPrompt.test.ts
- p05: expected packages/core/src/collectors/serverLogs.ts; got packages/mcp-server/src/viteApp.integration.test.ts, packages/mcp-server/src/tools.integration.test.ts, packages/mcp-server/src/memory.integration.test.ts
- p07: expected packages/core/src/files/rename.ts; got packages/core/src/files/rename.test.ts, packages/core/src/fixer/engine.test.ts, packages/mcp-server/src/clean.test.ts
- p10: expected apps/dashboard/src/hooks/useLiveEvents.ts; got packages/mcp-server/src/resilience.integration.test.ts, packages/core/src/session.test.ts, packages/core/src/session.ts
- p12: expected packages/core/src/fixer/history.ts; got packages/mcp-server/src/fixTools.ts, apps/dashboard/src/lib/fixes.ts, docs/rules.md
- p13: expected packages/core/src/browser/reach.ts; got packages/mcp-server/src/network.integration.test.ts, packages/core/src/browser/driver.test.ts, packages/mcp-server/src/viteApp.integration.test.ts
- p14: expected packages/core/src/timeout.ts; got packages/core/src/browser/driver.ts, packages/mcp-server/src/resilience.integration.test.ts, packages/core/src/errors.ts
