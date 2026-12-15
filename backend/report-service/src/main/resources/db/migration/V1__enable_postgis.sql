-- PostGIS is installed into public by the database bootstrap in deployed environments.
CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public;
SELECT public.postgis_lib_version();
