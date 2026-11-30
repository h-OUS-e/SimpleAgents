/* Create the files table, which holds one row for every file whose bytes are kept in the bucket. */

-- Let a file point at the run that made it together with the owner of that run
alter table runs add constraint runs_id_owner_id_key unique (id, owner_id);

-- ------------------------------------------------------------------
-- files
-- ------------------------------------------------------------------

-- Hold one row per file, which a user uploaded or a run made
create table files (
	id uuid primary key,
	owner_id uuid not null references users (id) on delete cascade,
	created_at timestamptz not null default now(),
	updated_at timestamptz not null default now(),
	content_type text not null,
	byte_size bigint not null check (byte_size >= 0),
	file_name text,
	run_id uuid,

	-- Let another table point at a file together with its owner
	unique (id, owner_id),

	-- Keep the file when the run that made it is deleted, forgetting only which run that was
	foreign key (run_id, owner_id) references runs (id, owner_id) on delete set null (run_id)
);

create index files_owner_id_created_at_index on files (owner_id, created_at desc);
create index files_run_id_index on files (run_id);

create trigger set_files_updated_at
	before update on files
	for each row execute function set_updated_at();

alter table files enable row level security;

-- Let an owner read and write its own files and no others
create policy files_owner_policy on files
	for all
	to row_owner
	using (owner_id = (select current_owner_id()))
	with check (owner_id = (select current_owner_id()));

grant select, insert, update, delete on files to row_owner;
