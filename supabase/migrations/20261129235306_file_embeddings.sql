/* Create the file_embeddings table, which holds the embedding of each embedded file, so the files
	similar to one can be found by comparing embeddings. */

-- Install pgvector where Supabase keeps extensions, creating that schema on a plain Postgres
create schema if not exists extensions;
create extension if not exists vector with schema extensions;

-- Let an owner transaction use the vector type and the operators that compare embeddings
grant usage on schema extensions to row_owner;

-- ------------------------------------------------------------------
-- file_embeddings
-- ------------------------------------------------------------------

-- Hold one embedding per embedded file, with the model that made it
create table file_embeddings (
	id uuid primary key,
	owner_id uuid not null references users (id) on delete cascade,
	created_at timestamptz not null default now(),
	updated_at timestamptz not null default now(),
	file_id uuid not null unique,
	embedding_model text not null,
	embedding extensions.vector(768) not null,

	-- Point at a file of the same owner, and go when that file is deleted
	foreign key (file_id, owner_id) references files (id, owner_id) on delete cascade
);

create index file_embeddings_owner_id_index on file_embeddings (owner_id);

create trigger set_file_embeddings_updated_at
	before update on file_embeddings
	for each row execute function set_updated_at();

alter table file_embeddings enable row level security;

-- Let an owner read and write the embeddings of its own files and no others
create policy file_embeddings_owner_policy on file_embeddings
	for all
	to row_owner
	using (owner_id = (select current_owner_id()))
	with check (owner_id = (select current_owner_id()));

grant select, insert, update, delete on file_embeddings to row_owner;
