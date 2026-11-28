# Repository Guidelines

## Project Structure & Module Organization

- `src/keitaro_app/api/` contains FastAPI routes and schemas. Put campaign creation, recovery, and offer allocation logic in `services/`.
- `src/keitaro_app/integrations/` contains the Keitaro Admin API client. `src/keitaro_app/db/` manages the PostgreSQL journal and locking. Put schema changes in `src/migrations/versions/`.
- `src/keitaro_app/web/` holds the Russian-language interface and its HTML, CSS, and JavaScript. It has no build step.

## Build, Test, and Development Commands

- `uv sync --locked` installs dependencies. Use Python 3.11 or later.
- Copy `.env.example` to `.env` if needed and set `DATABASE_URL`, `KEITARO_URL`, and `KEITARO_API_KEY`. Keep credentials out of commits and browser code.
- `uv run --locked alembic upgrade head` applies migrations to the configured local PostgreSQL database.
- `uv run --locked uvicorn keitaro_app.main:app --host 127.0.0.1` starts the local app on port 8000.
- Run `uv run --locked --extra lint ruff check src tests` for linting and `uv run --locked --extra lint ruff format --check src tests` for formatting.

## Coding Style & Naming Conventions

Use four-space indentation in Python, `snake_case` for modules and functions, and `PascalCase` for classes. Add type annotations to function signatures and follow Ruff’s 110-character line length. Match the browser code’s two-space indentation and `camelCase` function names.

## Testing Guidelines

Run `uv run --locked --extra test pytest -q`. Use `test_*.py` files and `test_*` functions. Put isolated logic tests in `tests/unit/` and API workflow tests in `tests/integration/`. Set `TEST_DATABASE_URL` to a separate PostgreSQL database to enable integration tests. Their fixtures apply migrations in a temporary schema and simulate the Keitaro API. For changes to redirects or click reporting, verify behavior with an external test tracker as described in `README.md`.

## Commit & Pull Request Guidelines

Use Conventional Commits with the format `<type>(<optional scope>): <description>`. Write a short, imperative description, such as `feat: build Keitaro campaign and offer manager` or `docs: add repository contributor guidelines`. Mark breaking changes with `!` before the colon or a `BREAKING CHANGE:` footer.

In pull requests, summarize behavior changes and verification, link related issues when available, and call out migration or configuration changes. Include screenshots for visible UI changes.
