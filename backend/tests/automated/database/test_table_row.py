"""Compare every row model to its table, so a migration and its row model cannot drift apart."""

import importlib
import pkgutil
import types
from typing import Union, get_args, get_origin

import app.database.tables
from app.database.database import Database, DatabaseConnection
from app.database.tables.table_row import OwnedTableRow, TableRow, create_row_id

# Names the Postgres schema that holds the tables of the backend
TABLE_SCHEMA = "public"


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Return every row model, importing each module of the tables package so none is missed
def collect_row_models() -> dict[str, type[TableRow]]:
	for module in pkgutil.iter_modules(app.database.tables.__path__):
		importlib.import_module(f"{app.database.tables.__name__}.{module.name}")

	row_models: dict[str, type[TableRow]] = {}
	unvisited_row_models = list(TableRow.__subclasses__())
	while unvisited_row_models:
		row_model = unvisited_row_models.pop()
		unvisited_row_models.extend(row_model.__subclasses__())
		if "table_name" in vars(row_model):
			row_models[row_model.table_name] = row_model
	return row_models


# Return whether each field of a row model accepts None, keyed by field name
def read_field_nullability(row_model: type[TableRow]) -> dict[str, bool]:
	field_nullability: dict[str, bool] = {}
	for field_name, field in row_model.model_fields.items():
		is_union = get_origin(field.annotation) in (Union, types.UnionType)
		field_nullability[field_name] = is_union and type(None) in get_args(field.annotation)
	return field_nullability


# Return whether each column of a table accepts null, keyed by column name
async def read_column_nullability(
	database_connection: DatabaseConnection, table_name: str
) -> dict[str, bool]:
	cursor = await database_connection.execute(
		"select column_name, is_nullable from information_schema.columns "
		"where table_schema = %s and table_name = %s",
		(TABLE_SCHEMA, table_name),
	)
	return {
		column["column_name"]: column["is_nullable"] == "YES" for column in await cursor.fetchall()
	}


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
			column_nullability = await read_column_nullability(database_connection, table_name)

			assert read_field_nullability(row_model) == column_nullability, table_name


def test_only_the_users_table_has_no_owner() -> None:
	unowned_table_names = {
		table_name
		for table_name, row_model in collect_row_models().items()
		if not issubclass(row_model, OwnedTableRow)
	}

	assert unowned_table_names == {"users"}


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


async def test_every_owned_table_has_an_owner_policy(database: Database) -> None:
	async with database.open_backend_transaction() as database_connection:
		cursor = await database_connection.execute(
			"select tablename from pg_policies "
			"where schemaname = %s and roles = '{row_owner}' and qual like %s",
			(TABLE_SCHEMA, "%current_owner_id()%"),
		)
		protected_table_names = {table["tablename"] for table in await cursor.fetchall()}

	assert protected_table_names == set(collect_row_models())
