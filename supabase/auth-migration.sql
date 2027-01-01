-- ContractLens auth migration. Run once in Supabase SQL Editor.
alter table public.cl_contracts add column if not exists user_id text not null default 'demo';
update public.cl_contracts set user_id = 'demo' where user_id is null;
create index if not exists cl_contracts_user_idx on public.cl_contracts(user_id);
create table if not exists public.cl_users (
  id text primary key,
  email text not null unique,
  password_hash text not null,
  created_at text not null default ''
);
create table if not exists public.cl_sessions (
  id text primary key,
  user_id text not null references public.cl_users(id) on delete cascade,
  token_hash text not null unique,
  expires_at text not null,
  created_at text not null default ''
);
create index if not exists cl_sessions_token_idx on public.cl_sessions(token_hash);
create index if not exists cl_sessions_user_idx on public.cl_sessions(user_id);
alter table public.cl_users enable row level security;
alter table public.cl_sessions enable row level security;
grant usage on schema public to service_role;
grant all privileges on all tables in schema public to service_role;
grant all privileges on all sequences in schema public to service_role;
notify pgrst, 'reload schema';
