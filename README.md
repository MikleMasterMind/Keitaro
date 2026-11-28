# Keitaro Campaign Manager

A FastAPI application for creating campaigns and editing offer assignments. Keitaro stores the campaign settings and click statistics. PostgreSQL stores the campaign creation journal.

## Local setup

You need uv, Python 3.11 or later, PostgreSQL, and a Keitaro Admin API key with access to catalogs, campaigns, flows, offers, and reports.

```bash
uv sync --locked
test -f .env || cp .env.example .env
```

If you already have a PostgreSQL server, create a database and user for the app and use their connection details in `.env`. Otherwise, follow the Docker setup below.

### PostgreSQL with Docker

Start a local PostgreSQL container. It maps container port `5432` to host port `55469` and initializes the test database.

```bash
docker run --rm -d --name keitaro-test-db \
  -e POSTGRES_USER=keitaro -e POSTGRES_PASSWORD=keitaro_test \
  -e POSTGRES_DB=keitaro_test \
  -p 127.0.0.1:55469:5432 postgres:18-alpine

docker exec keitaro-test-db pg_isready -h 127.0.0.1 -U keitaro -d keitaro_test
```

If `keitaro-test-db` is already running, run only the readiness check. Once it reports `accepting connections`, create the separate application database once.

```bash
docker exec keitaro-test-db createdb -U keitaro keitaro
```

Set the application connection in `.env` to the host port.

```dotenv
DATABASE_URL=postgresql+psycopg://keitaro:keitaro_test@127.0.0.1:55469/keitaro
```

Keep the container running while using the app or running integration tests. `docker stop keitaro-test-db` removes this temporary container and its databases.

### Configure and start the app

Set these values in `.env`.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | SQLAlchemy connection URL starting with `postgresql+psycopg://`. |
| `KEITARO_URL` | Tracker base URL or full Admin API URL ending in `/admin_api/v1`. |
| `KEITARO_API_KEY` | Admin API key used by the server. |
| `KEITARO_REPORT_TIMEZONE` | IANA time zone for daily click reports. Defaults to `Europe/Moscow`. |

If Uvicorn is already running, stop it with `Ctrl+C` to reload configuration from `.env`. Apply the migrations and start the server only after they succeed.

```bash
uv run --locked alembic upgrade head &&
  uv run --locked uvicorn keitaro_app.main:app --host 127.0.0.1
```

Open the [campaign manager](http://127.0.0.1:8000/) or the [interactive API documentation](http://127.0.0.1:8000/docs). The interface is in Russian. For network access, place the application behind an authenticated internal proxy. The API key stays on the server.

## Workflows

- **Create a campaign.** Enter a name, a two-letter country code, and an offer ID. Select a tracking domain, campaign group, and traffic source from Keitaro. The application creates a disabled campaign, verifies that one flow sends traffic from the selected country to Google and the fallback flow sends other traffic to the offer, then activates the campaign.
- **Retry campaign creation.** Submit the same values again after an uncertain result. The browser keeps the last operation ID in the current tab. The server checks the journal and Keitaro before continuing. An unconfirmed write stays pending to prevent duplicates.
- **Edit offers.** Select a campaign and flow to see its offer shares and today's click count. Remove disables an offer and moves it to the bottom of the table. Restore makes it active again with automatic allocation. Pin a share to set a fixed whole percentage between 1 and 100. Active offers with automatic allocation split the remaining traffic. If you pin every active offer, the fixed shares must total 100%. The table turns amber for unsaved changes. Save to Keitaro applies the shares and stores the pins in PostgreSQL. Cancel restores the last loaded state.

## Project layout

| Path | Responsibility |
| --- | --- |
| `src/keitaro_app/api` | HTTP routes, request validation, and documented response models. |
| `src/keitaro_app/services` | Campaign creation and recovery, offer edits, and share calculation. |
| `src/keitaro_app/integrations` | Keitaro Admin API client. |
| `src/keitaro_app/db` | SQLAlchemy model for the PostgreSQL journal and operation locking. |
| `src/keitaro_app/web` | HTML, CSS, and JavaScript interface with no build step. |
| `src/migrations` | Alembic migrations. |
| `tests` | Unit and integration tests. |

## Verification

```bash
uv run --locked --extra lint ruff check src tests
uv run --locked --extra lint ruff format --check src tests
uv run --locked --extra test pytest -q
```

Set `TEST_DATABASE_URL` to run the integration tests against a separate PostgreSQL database. The following command uses the Docker setup above.

```bash
TEST_DATABASE_URL='postgresql+psycopg://keitaro:keitaro_test@127.0.0.1:55469/keitaro_test' \
  uv run --locked --extra test pytest -q
```

The integration tests create a temporary schema, apply migrations, and use a simulated Keitaro Admin API. Without `TEST_DATABASE_URL`, pytest skips the six integration tests.

On an external test tracker, name the first campaign `test_efanov_company_01` and increment the suffix for additional campaigns. Check that traffic from the selected country goes to Google and traffic from another country goes to the offer. Compare today's click counts with a Keitaro report in the same time zone. Then disable one of several active offers, save, and reload. Verify that the disabled row is at the bottom of the list, restore it, and check the saved shares.

The Keitaro emulator supports checking campaign configuration and persisted offer states. Verifying actual redirects and click counts requires a test tracker with a working campaign domain and reporting API.
