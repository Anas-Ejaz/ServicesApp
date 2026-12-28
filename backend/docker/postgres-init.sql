-- Runs only when the Docker Postgres volume is first created.
-- The app database (servicesapp) is created by POSTGRES_DB.
-- Tests use this separate database and wipe/recreate its schema only.
CREATE DATABASE servicesapp_test;
