#!/bin/sh
# Give the app its own database role, which is not a superuser: PostgreSQL does not apply row-level
# security to superusers. The stack runs this once at every start, before the app; it may run any number
# of times. PGHOST, PGDATABASE, PGUSER and PGPASSWORD name the superuser that the postgres image creates.
set -eu

if [ "$APP_DB_USER" = "$PGUSER" ]; then
    echo "The app's role and the superuser must be different. Set OMNISPACE_DB_USER to another name." >&2
    exit 1
fi

psql --quiet --set ON_ERROR_STOP=1 --set app="$APP_DB_USER" --set password="$APP_DB_PASSWORD" --set db="$PGDATABASE" <<'SQL'
SELECT format('CREATE ROLE %I', :'app') WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'app') \gexec
ALTER ROLE :"app" WITH LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB PASSWORD :'password';
ALTER DATABASE :"db" OWNER TO :"app";
ALTER SCHEMA public OWNER TO :"app";
-- Tables made before the app had its own role belong to the superuser.
SELECT format('ALTER TABLE public.%I OWNER TO %I', tablename, :'app')
FROM pg_tables WHERE schemaname = 'public' AND tablename LIKE 'omnispace\_%' AND tableowner <> :'app' \gexec
SQL
echo "Database role '$APP_DB_USER' is ready."
