-- The program's own database user. It owns nothing, so row level security and the locked tables hold for it.
-- Run as the owner, after the migrations:  psql -v password="'...'" -f deploy/app_role.sql
do $$ begin
  if not exists (select from pg_roles where rolname = 'precisiongate_app') then
    create role precisiongate_app login nosuperuser nocreatedb nocreaterole nobypassrls;
  end if;
end $$;
alter role precisiongate_app password :password;
grant usage on schema public to precisiongate_app;
grant select, insert, update on all tables in schema public to precisiongate_app;
grant usage, select on all sequences in schema public to precisiongate_app;
revoke insert, update on alembic_version from precisiongate_app;
