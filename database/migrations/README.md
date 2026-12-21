# Database migrations

All schema changes require Alembic migrations.

Week 1 (AG-T008 - done):
1. Initialize Alembic. - `alembic.ini` (repo root) + `env.py` / `script.py.mako` here.
2. Configure DATABASE_URL. - `env.py` falls back to `backend/app/core/config.py`'s
   validated `settings.database_url` when `sqlalchemy.url` isn't set on the
   Alembic `Config` object, so the URL is validated in exactly one place.
3. Create baseline migration. - `versions/f4389d072ee7_baseline_organizations_and_workspaces.py`
   (organizations + workspaces, matching `backend/app/core/models.py`).
4. Add clean-install and supported-upgrade migration tests. - see
   `../../tests/integration/test_migrations.py`: empty-database upgrade/downgrade,
   and downgrade/re-upgrade against a database that already holds a row
   (the "populated" case), run against a throwaway SQLite target since the
   ORM models use dialect-portable types. Also verified manually against the
   real Postgres dialect via `alembic upgrade head --sql` (offline mode).

Running migrations for real (against the docker-compose Postgres):
```
alembic upgrade head        # apply all migrations
alembic downgrade -1        # roll back one revision
alembic revision --autogenerate -m "short description"   # new migration
```
Run these from the repo root (where `alembic.ini` lives) with the `api`
container's dependencies installed, or `docker compose exec api alembic ...`
once a migration-runner entrypoint is wired into that service.
