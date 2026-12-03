"""Build a table of each table kind on the local Postgres and check who reads and writes it.

The SQL below is the SQL of the rules under "Table kinds" in `backend/app/database/AGENTS.md`,
so a change to either belongs in both.
"""

from collections.abc import AsyncGenerator
from typing import ClassVar
from uuid import UUID

import psycopg
import pytest
from psycopg import sql

from app.database.database import Database, DatabaseConnection
from app.database.tables.table_row import (
	OwnedTableRow,
	PublicTableRow,
	SharedTableRow,
	ShareTableRow,
	TableRow,
	create_row_id,
)
from tests.automated.database.conftest import create_test_user, delete_test_user
from tests.automated.database.table_rules import (
	list_table_rule_violations,
	read_column_nullability,
	read_field_nullability,
)

# Names a schema of its own for the tables of these tests, so the backend never sees them
TABLE_KIND_SCHEMA = "table_kind_tests"

# Create an owned table, which only its owner reads and writes
OWNED_TABLE_SQL = """
create table postcard_drafts (
	id uuid primary key,
	owner_id uuid not null references users (id) on delete cascade,
	created_at timestamptz not null default now(),
	updated_at timestamptz not null default now(),
	draft_text text not null,

	unique (id, owner_id)
);

create index postcard_drafts_owner_id_index on postcard_drafts (owner_id);

create trigger set_postcard_drafts_updated_at
	before update on postcard_drafts
	for each row execute function set_updated_at();

alter table postcard_drafts enable row level security;

create policy postcard_drafts_owner_policy on postcard_drafts
	for all
	to row_owner
	using (owner_id = (select current_owner_id()))
	with check (owner_id = (select current_owner_id()));

grant select, insert, update, delete on postcard_drafts to row_owner;
"""

# Create a shared table and its shares table, which the users its owner named also read
SHARED_TABLE_SQL = """
create table postcard_ideas (
	id uuid primary key,
	owner_id uuid not null references users (id) on delete cascade,
	created_at timestamptz not null default now(),
	updated_at timestamptz not null default now(),
	idea_text text not null,

	unique (id, owner_id)
);

create index postcard_ideas_owner_id_index on postcard_ideas (owner_id);

create trigger set_postcard_ideas_updated_at
	before update on postcard_ideas
	for each row execute function set_updated_at();

alter table postcard_ideas enable row level security;

create policy postcard_ideas_owner_policy on postcard_ideas
	for all
	to row_owner
	using (owner_id = (select current_owner_id()))
	with check (owner_id = (select current_owner_id()));

grant select, insert, update, delete on postcard_ideas to row_owner;

create table postcard_ideas_shares (
	id uuid primary key,
	owner_id uuid not null references users (id) on delete cascade,
	created_at timestamptz not null default now(),
	updated_at timestamptz not null default now(),
	postcard_idea_id uuid not null,
	shared_with_user_id uuid not null references users (id) on delete cascade,

	unique (postcard_idea_id, shared_with_user_id),

	foreign key (postcard_idea_id, owner_id) references postcard_ideas (id, owner_id)
		on delete cascade
);

create index postcard_ideas_shares_owner_id_index on postcard_ideas_shares (owner_id);
create index postcard_ideas_shares_shared_with_user_id_index
	on postcard_ideas_shares (shared_with_user_id);

create trigger set_postcard_ideas_shares_updated_at
	before update on postcard_ideas_shares
	for each row execute function set_updated_at();

alter table postcard_ideas_shares enable row level security;

create policy postcard_ideas_shares_owner_policy on postcard_ideas_shares
	for all
	to row_owner
	using (owner_id = (select current_owner_id()))
	with check (owner_id = (select current_owner_id()));

create policy postcard_ideas_shares_shared_with_user_policy on postcard_ideas_shares
	for select
	to row_owner
	using (shared_with_user_id = (select current_owner_id()));

grant select, insert, delete on postcard_ideas_shares to row_owner;

create policy postcard_ideas_shared_with_user_policy on postcard_ideas
	for select
	to row_owner
	using ((id, owner_id) in (
		select postcard_idea_id, owner_id from postcard_ideas_shares
		where shared_with_user_id = (select current_owner_id())
	));
"""

# Create a public table, which every user reads and only the backend writes
PUBLIC_TABLE_SQL = """
create table postcard_samples (
	id uuid primary key,
	created_at timestamptz not null default now(),
	updated_at timestamptz not null default now(),
	sample_text text not null
);

create trigger set_postcard_samples_updated_at
	before update on postcard_samples
	for each row execute function set_updated_at();

alter table postcard_samples enable row level security;

create policy postcard_samples_every_user_policy on postcard_samples
	for select
	to row_owner
	using (true);

grant select on postcard_samples to row_owner;
"""

# Names the foreign key that lets a share point only at a postcard idea of its own owner
SHARE_FOREIGN_KEY_NAME = "postcard_ideas_shares_postcard_idea_id_owner_id_fkey"


# ------------------------------------------------------------------
# Row models
# ------------------------------------------------------------------


class PostcardDraftRow(OwnedTableRow):
	table_name: ClassVar[str] = "postcard_drafts"

	draft_text: str


class PostcardIdeaRow(SharedTableRow):
	table_name: ClassVar[str] = "postcard_ideas"

	idea_text: str


class PostcardIdeaShareRow(ShareTableRow):
	table_name: ClassVar[str] = "postcard_ideas_shares"

	postcard_idea_id: UUID


class PostcardSampleRow(PublicTableRow):
	table_name: ClassVar[str] = "postcard_samples"

	sample_text: str


class PostcardStampRow(TableRow):
	"""Hold a row of no table kind, which only the row model of users may be."""

	table_name: ClassVar[str] = "postcard_stamps"


# Holds the row model of every table these tests create, keyed by table name
ROW_MODELS: dict[str, type[TableRow]] = {
	row_model.table_name: row_model
	for row_model in (PostcardDraftRow, PostcardIdeaRow, PostcardIdeaShareRow, PostcardSampleRow)
}


# ------------------------------------------------------------------
# Fixtures
# ------------------------------------------------------------------


# Point the rest of a transaction at the schema of these tests, then at the tables of the backend
async def use_table_kind_schema(database_connection: DatabaseConnection) -> None:
	await database_connection.execute(
		sql.SQL("set local search_path to {}, public").format(sql.Identifier(TABLE_KIND_SCHEMA))
	)


# Remove the schema of these tests with every table in it
async def drop_table_kind_schema(database: Database) -> None:
	async with database.open_backend_transaction() as database_connection:
		await database_connection.execute(
			sql.SQL("drop schema if exists {} cascade").format(sql.Identifier(TABLE_KIND_SCHEMA))
		)


# Create a table of each table kind for the length of one test, in a schema of their own
@pytest.fixture(autouse=True)
async def table_kind_tables(database: Database) -> AsyncGenerator[None]:
	# Remove what a test that was stopped halfway left behind
	await drop_table_kind_schema(database)

	async with database.open_backend_transaction() as database_connection:
		# Create the schema and let an owner transaction reach the tables in it
		schema_name = sql.Identifier(TABLE_KIND_SCHEMA)
		await database_connection.execute(sql.SQL("create schema {}").format(schema_name))
		await database_connection.execute(
			sql.SQL("grant usage on schema {} to row_owner").format(schema_name)
		)

		# Create the tables with the SQL of the rules, which names no schema
		await use_table_kind_schema(database_connection)
		for table_sql in (OWNED_TABLE_SQL, SHARED_TABLE_SQL, PUBLIC_TABLE_SQL):
			await database_connection.execute(table_sql)

	yield
	await drop_table_kind_schema(database)


# Create a user a row is shared with, who exists only for the length of one test
@pytest.fixture
async def shared_with_user_id(database: Database) -> AsyncGenerator[UUID]:
	user_id = await create_test_user(database)
	yield user_id
	await delete_test_user(database, user_id)


# ------------------------------------------------------------------
# Table writes
# ------------------------------------------------------------------


# Return the name of a table of these tests together with its schema, for use in a query
def qualify_table_name(table_name: str) -> sql.Identifier:
	return sql.Identifier(TABLE_KIND_SCHEMA, table_name)


# Insert a postcard draft on an open transaction, owned by whichever user the caller names
async def insert_postcard_draft(
	database_connection: DatabaseConnection, postcard_draft_owner_id: UUID
) -> UUID:
	postcard_draft_id = create_row_id()
	await database_connection.execute(
		sql.SQL("insert into {} (id, owner_id, draft_text) values (%s, %s, %s)").format(
			qualify_table_name("postcard_drafts")
		),
		(postcard_draft_id, postcard_draft_owner_id, "Rain at night"),
	)
	return postcard_draft_id


# Insert a postcard idea on an open transaction, owned by whichever user the caller names
async def insert_postcard_idea(
	database_connection: DatabaseConnection, postcard_idea_owner_id: UUID
) -> UUID:
	postcard_idea_id = create_row_id()
	await database_connection.execute(
		sql.SQL("insert into {} (id, owner_id, idea_text) values (%s, %s, %s)").format(
			qualify_table_name("postcard_ideas")
		),
		(postcard_idea_id, postcard_idea_owner_id, "A lighthouse in fog"),
	)
	return postcard_idea_id


# Insert a share on an open transaction, with whichever owner the caller names
async def insert_share(
	database_connection: DatabaseConnection,
	share_owner_id: UUID,
	postcard_idea_id: UUID,
	shared_with_user_id: UUID,
) -> UUID:
	share_id = create_row_id()
	await database_connection.execute(
		sql.SQL(
			"insert into {} (id, owner_id, postcard_idea_id, shared_with_user_id) "
			"values (%s, %s, %s, %s)"
		).format(qualify_table_name("postcard_ideas_shares")),
		(share_id, share_owner_id, postcard_idea_id, shared_with_user_id),
	)
	return share_id


# Insert a postcard sample on an open transaction, which names no owner
async def insert_postcard_sample(database_connection: DatabaseConnection) -> UUID:
	postcard_sample_id = create_row_id()
	await database_connection.execute(
		sql.SQL("insert into {} (id, sample_text) values (%s, %s)").format(
			qualify_table_name("postcard_samples")
		),
		(postcard_sample_id, "Greetings from the coast"),
	)
	return postcard_sample_id


# Create a postcard draft that an owner owns, in an owner transaction of its own
async def create_postcard_draft(database: Database, owner_id: UUID) -> UUID:
	async with database.open_owner_transaction(owner_id) as database_connection:
		return await insert_postcard_draft(database_connection, owner_id)


# Create a postcard idea that an owner owns, in an owner transaction of its own
async def create_postcard_idea(database: Database, owner_id: UUID) -> UUID:
	async with database.open_owner_transaction(owner_id) as database_connection:
		return await insert_postcard_idea(database_connection, owner_id)


# Share a postcard idea with a user, as the owner the caller names
async def create_share(
	database: Database, owner_id: UUID, postcard_idea_id: UUID, shared_with_user_id: UUID
) -> UUID:
	async with database.open_owner_transaction(owner_id) as database_connection:
		return await insert_share(
			database_connection, owner_id, postcard_idea_id, shared_with_user_id
		)


# Create a postcard sample as the backend, in a backend transaction of its own
async def create_postcard_sample(database: Database) -> UUID:
	async with database.open_backend_transaction() as database_connection:
		return await insert_postcard_sample(database_connection)


# Return the ids of every row of a table that a user may read
async def read_row_ids(database: Database, user_id: UUID, table_name: str) -> set[UUID]:
	async with database.open_owner_transaction(user_id) as database_connection:
		cursor = await database_connection.execute(
			sql.SQL("select id from {}").format(qualify_table_name(table_name))
		)
		return {row["id"] for row in await cursor.fetchall()}


# Update every row of a table as a user, and return how many rows Postgres let them update
async def update_rows(database: Database, user_id: UUID, table_name: str) -> int:
	async with database.open_owner_transaction(user_id) as database_connection:
		cursor = await database_connection.execute(
			sql.SQL("update {} set updated_at = now()").format(qualify_table_name(table_name))
		)
		return cursor.rowcount


# Delete every row of a table as a user, and return how many rows Postgres let them delete
async def delete_rows(database: Database, user_id: UUID, table_name: str) -> int:
	async with database.open_owner_transaction(user_id) as database_connection:
		cursor = await database_connection.execute(
			sql.SQL("delete from {}").format(qualify_table_name(table_name))
		)
		return cursor.rowcount


# ------------------------------------------------------------------
# Owned table
# ------------------------------------------------------------------


async def test_owned_row_is_read_by_its_owner_and_no_other_user(
	database: Database, owner_id: UUID, other_owner_id: UUID
) -> None:
	postcard_draft_id = await create_postcard_draft(database, owner_id)

	assert await read_row_ids(database, owner_id, "postcard_drafts") == {postcard_draft_id}
	assert await read_row_ids(database, other_owner_id, "postcard_drafts") == set()


async def test_owned_row_is_written_by_its_owner_and_no_other_user(
	database: Database, owner_id: UUID, other_owner_id: UUID
) -> None:
	await create_postcard_draft(database, owner_id)

	assert await update_rows(database, other_owner_id, "postcard_drafts") == 0
	assert await delete_rows(database, other_owner_id, "postcard_drafts") == 0
	assert await update_rows(database, owner_id, "postcard_drafts") == 1
	assert await delete_rows(database, owner_id, "postcard_drafts") == 1


async def test_refuses_an_owned_row_written_for_another_owner(
	database: Database, owner_id: UUID, other_owner_id: UUID
) -> None:
	with pytest.raises(psycopg.errors.InsufficientPrivilege):
		async with database.open_owner_transaction(owner_id) as database_connection:
			await insert_postcard_draft(database_connection, other_owner_id)


# ------------------------------------------------------------------
# Shared table
# ------------------------------------------------------------------


async def test_shared_row_is_read_by_its_owner_and_the_users_it_is_shared_with(
	database: Database, owner_id: UUID, shared_with_user_id: UUID, other_owner_id: UUID
) -> None:
	postcard_idea_id = await create_postcard_idea(database, owner_id)
	unshared_postcard_idea_id = await create_postcard_idea(database, owner_id)
	await create_share(database, owner_id, postcard_idea_id, shared_with_user_id)

	assert await read_row_ids(database, owner_id, "postcard_ideas") == {
		postcard_idea_id,
		unshared_postcard_idea_id,
	}
	assert await read_row_ids(database, shared_with_user_id, "postcard_ideas") == {postcard_idea_id}
	assert await read_row_ids(database, other_owner_id, "postcard_ideas") == set()


async def test_user_reads_the_rows_they_own_beside_the_rows_shared_with_them(
	database: Database, owner_id: UUID, shared_with_user_id: UUID
) -> None:
	postcard_idea_id = await create_postcard_idea(database, owner_id)
	own_postcard_idea_id = await create_postcard_idea(database, shared_with_user_id)
	await create_share(database, owner_id, postcard_idea_id, shared_with_user_id)

	assert await read_row_ids(database, shared_with_user_id, "postcard_ideas") == {
		postcard_idea_id,
		own_postcard_idea_id,
	}
	assert await read_row_ids(database, owner_id, "postcard_ideas") == {postcard_idea_id}


async def test_shared_row_is_written_by_its_owner_and_no_user_it_is_shared_with(
	database: Database, owner_id: UUID, shared_with_user_id: UUID
) -> None:
	postcard_idea_id = await create_postcard_idea(database, owner_id)
	await create_share(database, owner_id, postcard_idea_id, shared_with_user_id)

	assert await update_rows(database, shared_with_user_id, "postcard_ideas") == 0
	assert await delete_rows(database, shared_with_user_id, "postcard_ideas") == 0
	assert await update_rows(database, owner_id, "postcard_ideas") == 1
	assert await delete_rows(database, owner_id, "postcard_ideas") == 1


async def test_user_stops_reading_a_shared_row_when_its_owner_deletes_the_share(
	database: Database, owner_id: UUID, shared_with_user_id: UUID
) -> None:
	postcard_idea_id = await create_postcard_idea(database, owner_id)
	await create_share(database, owner_id, postcard_idea_id, shared_with_user_id)

	assert await delete_rows(database, owner_id, "postcard_ideas_shares") == 1

	assert await read_row_ids(database, shared_with_user_id, "postcard_ideas") == set()
	assert await read_row_ids(database, owner_id, "postcard_ideas") == {postcard_idea_id}


async def test_owner_reads_every_share_of_its_rows_and_a_user_only_the_shares_that_name_them(
	database: Database, owner_id: UUID, shared_with_user_id: UUID, other_owner_id: UUID
) -> None:
	postcard_idea_id = await create_postcard_idea(database, owner_id)
	share_id = await create_share(database, owner_id, postcard_idea_id, shared_with_user_id)
	other_share_id = await create_share(database, owner_id, postcard_idea_id, other_owner_id)

	assert await read_row_ids(database, owner_id, "postcard_ideas_shares") == {
		share_id,
		other_share_id,
	}
	assert await read_row_ids(database, shared_with_user_id, "postcard_ideas_shares") == {share_id}
	assert await read_row_ids(database, other_owner_id, "postcard_ideas_shares") == {other_share_id}


async def test_share_is_deleted_by_the_owner_of_its_row_and_not_by_the_user_it_names(
	database: Database, owner_id: UUID, shared_with_user_id: UUID
) -> None:
	postcard_idea_id = await create_postcard_idea(database, owner_id)
	await create_share(database, owner_id, postcard_idea_id, shared_with_user_id)

	assert await delete_rows(database, shared_with_user_id, "postcard_ideas_shares") == 0
	assert await read_row_ids(database, shared_with_user_id, "postcard_ideas") == {postcard_idea_id}
	assert await delete_rows(database, owner_id, "postcard_ideas_shares") == 1


async def test_refuses_a_share_of_the_row_of_another_owner(
	database: Database, owner_id: UUID, other_owner_id: UUID
) -> None:
	postcard_idea_id = await create_postcard_idea(database, owner_id)

	# Refuse a share that names its writer as the owner, since the row has another owner
	with pytest.raises(psycopg.errors.ForeignKeyViolation):
		await create_share(database, other_owner_id, postcard_idea_id, other_owner_id)

	# Refuse a share that names the owner of the row, since its writer is another user
	with pytest.raises(psycopg.errors.InsufficientPrivilege):
		async with database.open_owner_transaction(other_owner_id) as database_connection:
			await insert_share(database_connection, owner_id, postcard_idea_id, other_owner_id)

	assert await read_row_ids(database, other_owner_id, "postcard_ideas") == set()


async def test_share_of_the_row_of_another_owner_shares_nothing_without_the_foreign_key(
	database: Database, owner_id: UUID, other_owner_id: UUID
) -> None:
	postcard_idea_id = await create_postcard_idea(database, owner_id)
	async with database.open_backend_transaction() as database_connection:
		await database_connection.execute(
			sql.SQL("alter table {} drop constraint {}").format(
				qualify_table_name("postcard_ideas_shares"),
				sql.Identifier(SHARE_FOREIGN_KEY_NAME),
			)
		)

	await create_share(database, other_owner_id, postcard_idea_id, other_owner_id)

	# The policy compares the owner of a share to the owner of the row, so the share lets no one in
	assert await read_row_ids(database, other_owner_id, "postcard_ideas") == set()


async def test_refuses_a_second_share_of_a_row_with_the_same_user(
	database: Database, owner_id: UUID, shared_with_user_id: UUID
) -> None:
	postcard_idea_id = await create_postcard_idea(database, owner_id)
	await create_share(database, owner_id, postcard_idea_id, shared_with_user_id)

	with pytest.raises(psycopg.errors.UniqueViolation):
		await create_share(database, owner_id, postcard_idea_id, shared_with_user_id)


async def test_deletes_the_shares_of_a_deleted_row(
	database: Database, owner_id: UUID, shared_with_user_id: UUID
) -> None:
	postcard_idea_id = await create_postcard_idea(database, owner_id)
	await create_share(database, owner_id, postcard_idea_id, shared_with_user_id)

	assert await delete_rows(database, owner_id, "postcard_ideas") == 1

	assert await read_row_ids(database, owner_id, "postcard_ideas_shares") == set()


async def test_deletes_the_shares_that_name_a_deleted_user(
	database: Database, owner_id: UUID
) -> None:
	deleted_user_id = await create_test_user(database)
	postcard_idea_id = await create_postcard_idea(database, owner_id)
	await create_share(database, owner_id, postcard_idea_id, deleted_user_id)

	await delete_test_user(database, deleted_user_id)

	assert await read_row_ids(database, owner_id, "postcard_ideas_shares") == set()
	assert await read_row_ids(database, owner_id, "postcard_ideas") == {postcard_idea_id}


# ------------------------------------------------------------------
# Public table
# ------------------------------------------------------------------


async def test_public_row_is_read_by_every_user(
	database: Database, owner_id: UUID, other_owner_id: UUID
) -> None:
	postcard_sample_id = await create_postcard_sample(database)

	assert await read_row_ids(database, owner_id, "postcard_samples") == {postcard_sample_id}
	assert await read_row_ids(database, other_owner_id, "postcard_samples") == {postcard_sample_id}


async def test_public_row_is_written_by_the_backend_and_no_user(
	database: Database, owner_id: UUID
) -> None:
	postcard_sample_id = await create_postcard_sample(database)

	with pytest.raises(psycopg.errors.InsufficientPrivilege):
		async with database.open_owner_transaction(owner_id) as database_connection:
			await insert_postcard_sample(database_connection)
	with pytest.raises(psycopg.errors.InsufficientPrivilege):
		await update_rows(database, owner_id, "postcard_samples")
	with pytest.raises(psycopg.errors.InsufficientPrivilege):
		await delete_rows(database, owner_id, "postcard_samples")

	assert await read_row_ids(database, owner_id, "postcard_samples") == {postcard_sample_id}


async def test_public_row_stays_when_a_user_is_deleted(database: Database, owner_id: UUID) -> None:
	deleted_user_id = await create_test_user(database)
	postcard_sample_id = await create_postcard_sample(database)

	await delete_test_user(database, deleted_user_id)

	assert await read_row_ids(database, owner_id, "postcard_samples") == {postcard_sample_id}


# ------------------------------------------------------------------
# Table rules
# ------------------------------------------------------------------


async def test_base_row_model_of_every_table_kind_states_the_columns_of_its_table(
	database: Database,
) -> None:
	async with database.open_backend_transaction() as database_connection:
		for table_name, row_model in ROW_MODELS.items():
			column_nullability = await read_column_nullability(
				database_connection, TABLE_KIND_SCHEMA, table_name
			)

			assert read_field_nullability(row_model) == column_nullability, table_name


async def test_tables_built_by_the_rules_of_their_table_kind_break_no_rule(
	database: Database,
) -> None:
	async with database.open_backend_transaction() as database_connection:
		violations = await list_table_rule_violations(
			database_connection, TABLE_KIND_SCHEMA, ROW_MODELS
		)

	assert violations == []


@pytest.mark.parametrize(
	("rule_breaking_sql", "expected_violations"),
	[
		pytest.param(
			"alter table postcard_drafts disable row level security",
			["postcard_drafts lacks row level security"],
			id="owned table without row level security",
		),
		pytest.param(
			"drop policy postcard_drafts_owner_policy on postcard_drafts",
			["postcard_drafts lacks its owner policy"],
			id="owned table without its owner policy",
		),
		pytest.param(
			"alter policy postcard_drafts_owner_policy on postcard_drafts to public",
			[
				"postcard_drafts lacks its owner policy",
				"postcard_drafts has the policy postcard_drafts_owner_policy, "
				"which follows no rule of its table kind",
			],
			id="owned table whose owner policy binds another role",
		),
		pytest.param(
			"create policy postcard_drafts_every_user_policy on postcard_drafts "
			"for select to row_owner using (true)",
			[
				"postcard_drafts has the policy postcard_drafts_every_user_policy, "
				"which follows no rule of its table kind"
			],
			id="owned table with the policy of a public table",
		),
		pytest.param(
			"drop policy postcard_ideas_shared_with_user_policy on postcard_ideas",
			["postcard_ideas lacks its shared with user policy"],
			id="shared table without its shared with user policy",
		),
		pytest.param(
			"drop policy postcard_ideas_shares_shared_with_user_policy on postcard_ideas_shares",
			["postcard_ideas_shares lacks its shared with user policy"],
			id="shares table without its shared with user policy",
		),
		pytest.param(
			"drop policy postcard_ideas_shares_owner_policy on postcard_ideas_shares",
			["postcard_ideas_shares lacks its owner policy"],
			id="shares table without its owner policy",
		),
		pytest.param(
			"drop policy postcard_samples_every_user_policy on postcard_samples",
			["postcard_samples lacks its every user policy"],
			id="public table without its every user policy",
		),
		pytest.param(
			"grant insert on postcard_samples to row_owner",
			[
				"postcard_samples grants row_owner INSERT, SELECT, "
				"where a public table grants SELECT alone"
			],
			id="public table that row_owner may write",
		),
		pytest.param(
			"revoke select on postcard_samples from row_owner",
			["postcard_samples grants row_owner nothing, where a public table grants SELECT alone"],
			id="public table that row_owner may not read",
		),
	],
)
async def test_reports_a_table_that_breaks_a_rule_of_its_table_kind(
	database: Database, rule_breaking_sql: str, expected_violations: list[str]
) -> None:
	async with database.open_backend_transaction() as database_connection:
		await use_table_kind_schema(database_connection)
		await database_connection.execute(rule_breaking_sql)

		violations = await list_table_rule_violations(
			database_connection, TABLE_KIND_SCHEMA, ROW_MODELS
		)

	assert violations == expected_violations


async def test_reports_a_row_model_that_extends_the_base_of_no_table_kind(
	database: Database,
) -> None:
	async with database.open_backend_transaction() as database_connection:
		# Create a table that follows every rule a table of no table kind can follow
		await use_table_kind_schema(database_connection)
		await database_connection.execute(
			"create table postcard_stamps ("
			"id uuid primary key, "
			"created_at timestamptz not null default now(), "
			"updated_at timestamptz not null default now())"
		)
		await database_connection.execute("alter table postcard_stamps enable row level security")

		violations = await list_table_rule_violations(
			database_connection, TABLE_KIND_SCHEMA, {"postcard_stamps": PostcardStampRow}
		)

	assert violations == [
		"postcard_stamps has a row model that extends the base row model of no table kind"
	]


async def test_reports_a_shared_table_that_has_no_shares_table(database: Database) -> None:
	async with database.open_backend_transaction() as database_connection:
		violations = await list_table_rule_violations(
			database_connection, TABLE_KIND_SCHEMA, {"postcard_ideas": PostcardIdeaRow}
		)

	assert violations == ["postcard_ideas lacks its shares table postcard_ideas_shares"]


async def test_reports_a_shares_table_that_no_shared_table_has(database: Database) -> None:
	async with database.open_backend_transaction() as database_connection:
		violations = await list_table_rule_violations(
			database_connection,
			TABLE_KIND_SCHEMA,
			{"postcard_ideas_shares": PostcardIdeaShareRow},
		)

	assert violations == ["postcard_ideas_shares holds the shares of no shared table"]
