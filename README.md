# Mantle AI

Mantle is a local, open-source workspace for building software with several LLMs. It is not an
LLM. It calls the providers you choose, with your own API keys.

[![CI](https://github.com/MohammadAnas-07/MantleAI/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/MohammadAnas-07/MantleAI/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)

## The problem

You switch models in the middle of a task and lose the context. Then you paste the same
requirements again. Mantle keeps your requirements, decisions, tasks, a rolling chat summary and
your indexed code in a local database. Any model can pick up where the last one stopped.

## What you get

- Projects, with provider API keys stored encrypted.
- Streaming chat, and model switching in the middle of a conversation.
- Project memory (requirements, decisions, tasks) that goes into every prompt.
- Code indexing and search. Answers cite the code as `path:lines`.
- A project profile (languages, dependencies, commands) read from your files without a model.
- A workflow page with five stages. Nothing is saved until you approve it.

![A chat reply that answers with the file and lines it used, backend/app/main.py:6-7, next to the project's decisions in the side panel](landing/public/screenshots/chat-cited-code.png)

More screenshots and a demo are on the [live site](https://mohammadanas-07.github.io/MantleAI/).

## Quick start

You need Docker Desktop (running), Python 3.12+, Node.js 22+ and Git. Setup takes about 10
minutes. [docs/setup.md](docs/setup.md) explains every step in more detail.

**1. Clone and start the database.**

```bash
git clone https://github.com/MohammadAnas-07/MantleAI.git
cd MantleAI
docker compose up -d
```

You should see the `db` container start. PostgreSQL listens on `127.0.0.1:5433`.

**2. Create the Python environment.**

| Windows (PowerShell)         | macOS / Linux               |
| ---------------------------- | --------------------------- |
| `cd backend`                 | `cd backend`                |
| `python -m venv .venv`       | `python3 -m venv .venv`     |
| `.venv\Scripts\Activate.ps1` | `source .venv/bin/activate` |

Run `pip install -e ".[dev]"`. Your prompt starts with `(.venv)` when the environment is active.

**3. Create `.env` and the encryption key.**

| Windows (PowerShell)          | macOS / Linux          |
| ----------------------------- | ---------------------- |
| `Copy-Item .env.example .env` | `cp .env.example .env` |

Generate a key and paste the output after `MASTER_ENCRYPTION_KEY=` in `backend/.env`:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

**4. Create the tables and seed the data.**

```bash
alembic upgrade head
python -m app.db.seed
```

The first command runs the migrations. The second adds the local user and the model catalog.

**5. Start the API.**

```bash
uvicorn app.main:app --reload
```

You should see `Uvicorn running on http://127.0.0.1:8000`. The API docs are at `/docs`.

**6. Start the web app.** Open a second terminal.

```bash
cd frontend
npm install
npm run dev
```

Open <http://127.0.0.1:5173>. Go to the settings and add a provider key. A free Google AI Studio
key is enough for chat and for indexing.

## Environment variables

Set these in `backend/.env`. [`backend/.env.example`](backend/.env.example) lists all of them,
with comments.

| Name                    | Required   | What it does                                                                    | Default                                                    |
| ----------------------- | ---------- | ------------------------------------------------------------------------------- | ---------------------------------------------------------- |
| `MASTER_ENCRYPTION_KEY` | Yes        | Fernet key that encrypts your provider keys. The API will not start without it. | none                                                       |
| `DATABASE_URL`          | Yes        | Database the API uses.                                                          | `postgresql+asyncpg://mantle:mantle@127.0.0.1:5433/mantle` |
| `TEST_DATABASE_URL`     | For pytest | Database the tests use. Its name must end in `_test`.                           | none                                                       |
| `INDEX_COST_LIMIT_USD`  | No         | Indexing above this estimate needs `force`.                                     | `1.00`                                                     |
| `ALLOW_REMOTE_CLIENTS`  | No         | Lets other computers call the API. Mantle has no login: leave it off.           | `false`                                                    |

**Warning:** if you lose or change `MASTER_ENCRYPTION_KEY`, your saved provider keys can't be
read. You would add them again.

## How it works

```text
Browser (React) --> FastAPI --> LiteLLM gateway --> model providers
                       |
                       +--> PostgreSQL 16 + pgvector (Docker)
```

Mantle is one FastAPI process, split into modules. Every model call goes through one gateway
module built on LiteLLM, and each call is logged to a usage table. For each message, a context
builder assembles the prompt from pinned memory, the project profile, the rolling summary,
retrieved code and recent messages, within the chosen model's token budget. See
[docs/architecture.md](docs/architecture.md).

## Privacy and security

- Your data stays in the local PostgreSQL volume.
- Indexing sends your code to the embedding provider (by default Google,
  `gemini/gemini-embedding-001`). So does every chat message in an indexed project, as the search
  query. Free tiers may use what you send for training. Don't index code you may not share.
- Mantle has no login. Run it only on your own machine.
- The API answers only local clients, unless you turn on `ALLOW_REMOTE_CLIENTS`.
- Provider keys are never returned or logged. Mantle runs no shell commands.

Full details, including which files indexing skips: [docs/security.md](docs/security.md).

## Known limitations

- Chat and model switching have been run for real only on Gemini models.
- Index runs and agent runs stop when the server restarts.
- There is no automatic backup. See [backup and restore](docs/setup.md#backup-and-restore).

More in [docs/known-issues.md](docs/known-issues.md). What comes next: [docs/roadmap.md](docs/roadmap.md).

## Troubleshooting

| Problem                                       | Cause and fix                                                                                                                                         |
| --------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| The API will not start.                       | `MASTER_ENCRYPTION_KEY` is empty in `backend/.env`. Generate a key (step 3) and restart.                                                              |
| Port 5433 is busy.                            | Another program uses it. Change the port in `docker-compose.yml` and in `DATABASE_URL`.                                                               |
| `docker compose up` cannot connect to Docker. | Docker Desktop is not running. Start it, wait for "Engine running", and run the command again.                                                        |
| `alembic upgrade head` cannot connect.        | The database is not up, or `DATABASE_URL` uses another port. Run `docker compose ps` and check that the port is 5433.                                 |
| The web app cannot reach the API.             | The API is not running, or the addresses differ. Start `uvicorn`, and keep `VITE_API_BASE_URL` (`frontend/.env.example`) and `ALLOWED_HOSTS` in step. |
| Windows says "running scripts is disabled".   | PowerShell blocks `Activate.ps1`. Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.                                                     |

More errors: [docs/setup.md](docs/setup.md#common-errors).

## Development and contributing

From `backend`:

```bash
pytest
ruff check .
ruff format --check .
```

From `frontend`:

```bash
npm run typecheck
npm run lint
npm run test
npm run build
npm run format:check
npm run gen:api:check
```

Tests need no API keys and no network. pytest needs `TEST_DATABASE_URL` (see
[docs/setup.md](docs/setup.md)). CI runs all of these on every pull request. Read
[docs/rules.md](docs/rules.md) first. Use one branch per change, named `type/short-topic`, and
open a pull request. Never commit `.env`.

## License

MIT. See [LICENSE](LICENSE).
