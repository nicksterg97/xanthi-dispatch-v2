#!/bin/sh
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set=ON_ERROR_STOP=1 --set=app_password="$DISPATCH_DB_PASSWORD" <<'SQL'
CREATE ROLE dispatch_app LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
ALTER DATABASE dispatch OWNER TO dispatch_app;
GRANT USAGE, CREATE ON SCHEMA public TO dispatch_app;
SQL
