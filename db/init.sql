-- Lead table written by the n8n workflow. Runs once on first start of the db container.
create table if not exists leads (
  id bigserial primary key,
  name text not null,
  email text not null,
  company text not null default '',
  role text not null default '',
  budget text not null default 'unknown',
  message text not null,
  score integer not null check (score between 0 and 100),
  tier text not null check (tier in ('hot', 'warm', 'cold')),
  reasons jsonb not null default '[]',
  reply_subject text not null,
  reply_body text not null,
  provider text not null,
  status text not null default 'awaiting_approval'
    check (status in ('awaiting_approval', 'replied', 'rejected', 'approval_invalid')),
  -- Must be present in the approval link, so a guessed resume URL cannot send mail.
  approval_token uuid not null default gen_random_uuid(),
  created_at timestamptz not null default now(),
  decided_at timestamptz
);

create index if not exists leads_created_at_idx on leads (created_at desc);
create index if not exists leads_status_idx on leads (status);
