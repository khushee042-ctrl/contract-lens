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
