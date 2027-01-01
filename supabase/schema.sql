-- ContractLens Supabase schema. Run once in Supabase SQL Editor.
-- Service-role only: RLS enabled, no public policies (anon/authenticated get nothing).
create table if not exists public.cl_contracts (
  id text primary key, title text not null, filename text not null, file_path text not null,
  contract_type text not null, parties jsonb not null default '[]'::jsonb,
  effective_date text, expiration_date text, auto_renewal boolean not null default false,
  renewal_notice_days integer, notice_deadline_date text,
  payment_terms jsonb not null default '[]'::jsonb, health_score integer not null,
  executive_summary text not null default '', status text not null default 'In Review',
  model_trace jsonb not null default '{}'::jsonb, created_at text not null default ''
);
create table if not exists public.cl_playbook (
  id integer primary key check (id = 1),
  max_notice_days integer not null default 30,
  require_liability_cap boolean not null default true,
  require_dpa boolean not null default true,
  require_termination_convenience boolean not null default true,
  max_renewal_uplift_pct integer not null default 5
);
create table if not exists public.cl_chunks (
  id text primary key,
  contract_id text not null references public.cl_contracts(id) on delete cascade,
  page_number integer not null, section_title text not null default 'General',
  content text not null, embedding jsonb not null default '[]'::jsonb
);
create table if not exists public.cl_risks (
  id text primary key,
  contract_id text not null references public.cl_contracts(id) on delete cascade,
  kind text not null, pillar text not null default 'General', severity text not null,
  title text not null, explanation text not null, suggested_redline text not null default '',
  source_page integer, source_quote text,
  consensus_verified boolean not null default false, consensus_note text not null default ''
);
create table if not exists public.cl_obligations (
  id text primary key,
  contract_id text not null references public.cl_contracts(id) on delete cascade,
  owner text not null, action_title text not null, due_date text,
  due_rule text not null default '', recurrence text not null default 'once',
  status text not null default 'pending', source_page integer, source_quote text
);
create table if not exists public.cl_reminders (
  id text primary key,
  contract_id text not null references public.cl_contracts(id) on delete cascade,
  obligation_id text, trigger_date text not null, message text not null,
  channel text not null default 'in_app', sent boolean not null default false
);
create index if not exists cl_chunks_contract_idx on public.cl_chunks(contract_id);
create index if not exists cl_risks_contract_idx on public.cl_risks(contract_id);
create index if not exists cl_obligations_contract_idx on public.cl_obligations(contract_id);
create index if not exists cl_reminders_contract_idx on public.cl_reminders(contract_id);
create index if not exists cl_reminders_trigger_idx on public.cl_reminders(trigger_date);
create index if not exists cl_contracts_created_idx on public.cl_contracts(created_at desc);
insert into public.cl_playbook (id) values (1) on conflict (id) do nothing;
alter table public.cl_contracts enable row level security;
alter table public.cl_playbook enable row level security;
alter table public.cl_chunks enable row level security;
alter table public.cl_risks enable row level security;
alter table public.cl_obligations enable row level security;
alter table public.cl_reminders enable row level security;
-- No policies on purpose: only the service_role key (server-side) can access.
-- Auth + per-user isolation (also in supabase/auth-migration.sql for existing projects)
alter table public.cl_contracts add column if not exists user_id text not null default 'demo';
create index if not exists cl_contracts_user_idx on public.cl_contracts(user_id);
create table if not exists public.cl_users (
  id text primary key, email text not null unique,
  password_hash text not null, created_at text not null default ''
);
create table if not exists public.cl_sessions (
  id text primary key,
  user_id text not null references public.cl_users(id) on delete cascade,
  token_hash text not null unique, expires_at text not null,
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
