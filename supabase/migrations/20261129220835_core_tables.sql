/* Create the core tables every app starts from: users, threads and runs.

	Row level security stays unforced, so the role that owns these tables reads every row. The
	backend acts as that role only for work that belongs to no owner. */

-- ------------------------------------------------------------------
-- users
-- ------------------------------------------------------------------

-- Hold one row per person, whose id is the owner_id of every row that person owns
create table users (
	id uuid primary key,
	created_at timestamptz not null default now(),
	updated_at timestamptz not null default now()
);

create trigger set_users_updated_at
	before update on users
	for each row execute function set_updated_at();

alter table users enable row level security;

-- Let an owner read its own user row and no other
create policy users_owner_policy on users
	for select
	to row_owner
	using (id = (select current_owner_id()));

grant select on users to row_owner;

-- ------------------------------------------------------------------
-- threads
-- ------------------------------------------------------------------

-- Hold one row per thread, which LangGraph checkpoints refer to by the same id
create table threads (
	id uuid primary key,
	owner_id uuid not null references users (id) on delete cascade,
	created_at timestamptz not null default now(),
	updated_at timestamptz not null default now(),
	graph_name text not null,

	-- Let another table point at a thread together with its owner
	unique (id, owner_id)
);

create index threads_owner_id_index on threads (owner_id);

create trigger set_threads_updated_at
	before update on threads
	for each row execute function set_updated_at();

alter table threads enable row level security;

-- Let an owner read and write its own threads and no others
create policy threads_owner_policy on threads
	for all
	to row_owner
	using (owner_id = (select current_owner_id()))
	with check (owner_id = (select current_owner_id()));

grant select, insert, update, delete on threads to row_owner;

-- ------------------------------------------------------------------
-- runs
-- ------------------------------------------------------------------

-- Hold one row per run, with what the graph received and what it reported
create table runs (
	id uuid primary key,
	owner_id uuid not null references users (id) on delete cascade,
	created_at timestamptz not null default now(),
	updated_at timestamptz not null default now(),
	thread_id uuid not null,
	run_status text not null
		check (run_status in ('in_progress', 'completed', 'cancelled', 'failed')),
	graph_input jsonb not null,
	graph_output jsonb,
	error_message text,

	-- Point at a thread of the same owner, so a run can never join the thread of another owner
	foreign key (thread_id, owner_id) references threads (id, owner_id) on delete cascade
);

create index runs_owner_id_index on runs (owner_id);
create index runs_thread_id_index on runs (thread_id);

create trigger set_runs_updated_at
	before update on runs
	for each row execute function set_updated_at();

alter table runs enable row level security;

-- Let an owner read and write its own runs and no others
create policy runs_owner_policy on runs
	for all
	to row_owner
	using (owner_id = (select current_owner_id()))
	with check (owner_id = (select current_owner_id()));

grant select, insert, update, delete on runs to row_owner;
