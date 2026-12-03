"""Compare every row model to its table, so a migration and its row model cannot drift apart."""

from app.database.database import Database
from app.database.tables.table_row import create_row_id
from tests.automated.database.table_rules import (
	collect_row_models,
	list_table_rule_violations,
	read_column_nullability,
	read_field_nullability,
	read_table_kind,
)

# Names the Postgres schema that holds the tables of the backend
TABLE_SCHEMA = "public"


# ------------------------------------------------------------------
# Row models
# ------------------------------------------------------------------


async def test_every_table_has_a_row_model(database: Database) -> None:
	async with database.open_backend_transaction() as database_connection:
		cursor = await database_connection.execute(
			"select table_name from information_schema.tables "
			"where table_schema = %s and table_type = 'BASE TABLE'",
			(TABLE_SCHEMA,),
		)
		table_names = {table["table_name"] for table in await cursor.fetchall()}

	assert table_names == set(collect_row_models())


async def test_every_row_model_matches_the_columns_of_its_table(database: Database) -> None:
	async with database.open_backend_transaction() as database_connection:
		for table_name, row_model in collect_row_models().items():
			column_nullability = await read_column_nullability(
				database_connection, TABLE_SCHEMA, table_name
			)

			assert read_field_nullability(row_model) == column_nullability, table_name


def test_only_the_users_table_has_no_table_kind() -> None:
	table_names_without_table_kind = {
		table_name
		for table_name, row_model in collect_row_models().items()
		if read_table_kind(row_model) is None
	}

	assert table_names_without_table_kind == {"users"}


def test_creates_row_ids_that_sort_by_creation_time() -> None:
	row_ids = [create_row_id() for _ in range(100)]

	assert row_ids == sorted(row_ids)


# ------------------------------------------------------------------
# Table rules
# ------------------------------------------------------------------


async def test_every_table_enables_row_level_security(database: Database) -> None:
	async with database.open_backend_transaction() as database_connection:
		cursor = await database_connection.execute(
			"select tablename from pg_tables where schemaname = %s and not rowsecurity",
			(TABLE_SCHEMA,),
		)
		unprotected_tables = await cursor.fetchall()

	assert unprotected_tables == []


async def test_every_table_follows_the_rules_of_its_table_kind(database: Database) -> None:
	async with database.open_backend_transaction() as database_connection:
		violations = await list_table_rule_violations(
			database_connection, TABLE_SCHEMA, collect_row_models()
		)

	assert violations == []
