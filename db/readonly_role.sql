-- Read-only role for the API service (run once as the database owner, after `python -m db.migrate`).
-- Replace the password, then give the API service DATABASE_URL=postgresql://api_reader:<password>@<host>/<db>.
-- The API can then only SELECT; it cannot insert, update, delete or migrate.
CREATE ROLE api_reader LOGIN PASSWORD 'change-me';
GRANT CONNECT ON DATABASE railway TO api_reader;
GRANT USAGE ON SCHEMA public TO api_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO api_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO api_reader;
