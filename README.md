# Mine Equipment API

[![CI](https://github.com/mynejosh-bot/mine-equipment-api/actions/workflows/ci.yml/badge.svg)](https://github.com/mynejosh-bot/mine-equipment-api/actions/workflows/ci.yml)

A backend for running the mobile fleet of an open-pit mine: the equipment register, hour-meter
readings, fuel, breakdowns, maintenance work orders, and the reliability numbers a maintenance
manager reports on every week (availability, MTBF, MTTR, services overdue).

The web front end is [**mine-ops-dashboard**](https://github.com/mynejosh-bot/mine-ops-dashboard).

Built with **Python, FastAPI, SQLAlchemy 2 and PostgreSQL**. Tested against SQLite and Postgres
in CI, type-checked with mypy in strict mode, and shipped as a Docker image.

> The data is simulated: a fictional copper-cobalt mine with 18 machines (CAT 777G haul trucks,
> Komatsu excavators, drill rigs, dozers…) and 90 days of history.

## Why this problem

On a mine, a haul truck that's down costs production every hour. Maintenance teams live by a
few numbers: how much of the time each machine was available, how often it fails, how long
repairs take, and which machines are about to miss a service. Those numbers are usually
pieced together from spreadsheets and radio calls. This API makes them the output of the
day-to-day records the field team already keeps.

## Quick start

```bash
uv sync
uv run python -m app.seed          # fictional mine + 90 days of history
uv run uvicorn app.main:app --reload
```

Open http://localhost:8000/docs for the interactive API docs. Demo logins (password `demo1234`):

| Email | Role | Can |
|---|---|---|
| `technician@demo-mine.cd` | technician | log hour readings, fuel and breakdowns |
| `supervisor@demo-mine.cd` | supervisor | plus create, start and close work orders |
| `admin@demo-mine.cd` | admin | plus manage users and the equipment register |

With Docker and Postgres instead: `docker compose up --build`, then seed with
`docker compose exec api /app/.venv/bin/python -m app.seed`.

## What it does

| Endpoint | Purpose |
|---|---|
| `POST /auth/token` | Log in (OAuth2 password flow), returns a JWT |
| `GET /equipment` | Fleet list, filter by status, type or area |
| `POST /equipment/{id}/hour-readings` | Record the hour meter (it can only go forward) |
| `POST /equipment/{id}/fuel` | Log a refuel |
| `POST /equipment/{id}/breakdowns` | Report a breakdown, machine goes `down` |
| `POST /breakdowns/{id}/resolve` | Close it, machine goes back to `operating` |
| `POST /work-orders`, `/start`, `/complete` | Planned and corrective maintenance |
| `GET /equipment/{id}/reliability?start&end` | Availability, MTBF, MTTR, fuel burn for a period |
| `GET /fleet/reliability?start&end` | The same numbers for every machine, worst availability first |
| `GET /equipment/{id}/hour-readings` | Hour-meter history (for utilisation charts) |
| `GET /maintenance/due` | Machines overdue or due within 10% of their service interval |
| `GET /fleet/summary` | Counts by status, open breakdowns, overdue services |

### The reliability numbers

- **Availability** = (period hours − downtime hours) ÷ period hours. Breakdowns that started
  before the period are clipped to it, and an open breakdown counts until the period ends.
- **MTBF** (mean time between failures) = operating hours ÷ failures in the period. Operating
  hours come from the hour-meter readings, which is how mines measure them.
- **MTTR** (mean time to repair) = average length of the closed breakdowns.

These live in [`app/metrics.py`](app/metrics.py) as pure functions, tested against
hand-worked examples in [`tests/test_metrics.py`](tests/test_metrics.py).

## Dashboard demo data

`uv run python -m app.snapshot <file>` records the API's responses for every view of the
companion dashboard, so its hosted demo can run without a database or a paid server.

## Design decisions

- **Business rules are enforced by the API, not left to the client.** The hour meter can't go
  backwards (a typo would corrupt every MTBF and service-due number), a machine can't have two
  open breakdowns (downtime would be counted twice), and completing a *preventive* work order
  resets the service clock while a *corrective* one doesn't.
- **Roles are checked against the database on every request**, not trusted from the token, so
  demoting someone takes effect immediately rather than when their token expires.
- **Login errors are identical for "no such user" and "wrong password"**, so the endpoint can't
  be used to find out which emails have accounts. Passwords are hashed with Argon2id.
- **API schemas are separate from database models.** Responses never include internal columns
  such as password hashes, and the API shape can change without a database migration.
- **All timestamps are stored as UTC.** Clients may send any timezone; the API converts on the
  way in. Mixing local and UTC times is one of the most common bugs in this kind of system.
- **Breakdown status wins over planned work.** Starting a work order on a machine that's broken
  down leaves it `down`, because that's the state that matters to the shift supervisor.

## Testing

```bash
uv run pytest            # SQLite in memory
uv run ruff check . && uv run mypy app
```

CI runs lint, strict type checks, the test suite on SQLite **and** on a real Postgres 16
service, then builds the Docker image.

## What I'd add for production

- Alembic migrations instead of `create_all` at startup
- Pagination and date filters on the list endpoints
- An audit log of who changed what, which mines need for safety investigations
- Offline sync for field tablets (readings logged underground with no signal)
- Rate limiting on the login endpoint
