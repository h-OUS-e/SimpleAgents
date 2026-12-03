"""Check the tables of one schema against the rules of their table kind.

`backend/app/database/AGENTS.md` states the rules under "Table kinds".
"""

import importlib
import pkgutil
import re
import types
from dataclasses import dataclass
from typing import Union, get_args, get_origin

import app.database.tables
from app.database.database import DatabaseConnection
from app.database.tables.table_row import (
	OwnedTableRow,
	PublicTableRow,
	SharedTableRow,
	ShareTableRow,
	TableRow,
)
from app.database.tables.users import UserRow

# Names the role every policy binds, which an owner transaction switches to
ROW_OWNER_ROLE_NAME = "row_owner"

# Lists the base row model of every table kind, each before the base it extends
TABLE_KIND_ROW_MODELS = (SharedTableRow, ShareTableRow, OwnedTableRow, PublicTableRow)

# Ends the name of the table that holds the shares of a shared table
SHARES_TABLE_NAME_SUFFIX = "_shares"

# Lists every privilege on a table that reads or changes its rows
ROW_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")

# Matches the user an owner transaction acts for, the way Postgres prints it in a policy
CURRENT_OWNER_ID_PATTERN = re.escape("( SELECT current_owner_id() AS current_owner_id)")


# ------------------------------------------------------------------
# Row models
# ------------------------------------------------------------------


# Return every row model of the tables package, importing each of its modules so none is missed
def collect_row_models() -> dict[str, type[TableRow]]:
	for module in pkgutil.iter_modules(app.database.tables.__path__):
		importlib.import_module(f"{app.database.tables.__name__}.{module.name}")

	row_models: dict[str, type[TableRow]] = {}
	unvisited_row_models = list(TableRow.__subclasses__())
	while unvisited_row_models:
		row_model = unvisited_row_models.pop()
		unvisited_row_models.extend(row_model.__subclasses__())

		# Skip the row models a test declares for tables of its own
		is_in_tables_package = row_model.__module__.startswith(f"{app.database.tables.__name__}.")
		if is_in_tables_package and "table_name" in vars(row_model):
			row_models[row_model.table_name] = row_model
	return row_models


# Return the base row model of the table kind a row model extends, or None when it extends none
def read_table_kind(row_model: type[TableRow]) -> type[TableRow] | None:
	for table_kind_row_model in TABLE_KIND_ROW_MODELS:
		if issubclass(row_model, table_kind_row_model):
			return table_kind_row_model
	return None


# Return whether each field of a row model accepts None, keyed by field name
def read_field_nullability(row_model: type[TableRow]) -> dict[str, bool]:
	field_nullability: dict[str, bool] = {}
	for field_name, field in row_model.model_fields.items():
		is_union = get_origin(field.annotation) in (Union, types.UnionType)
		field_nullability[field_name] = is_union and type(None) in get_args(field.annotation)
	return field_nullability


# Return whether each column of a table accepts null, keyed by column name
async def read_column_nullability(
	database_connection: DatabaseConnection, table_schema: str, table_name: str
) -> dict[str, bool]:
	cursor = await database_connection.execute(
		"select column_name, is_nullable from information_schema.columns "
		"where table_schema = %s and table_name = %s",
		(table_schema, table_name),
	)
	return {
		column["column_name"]: column["is_nullable"] == "YES" for column in await cursor.fetchall()
	}


# ------------------------------------------------------------------
# Policy rules
# ------------------------------------------------------------------


@dataclass(frozen=True)
class PolicyRule:
	"""State one policy a table needs, with patterns for the way Postgres prints its expressions."""

	policy_title: str
	command: str
	using_pattern: str
	check_pattern: str | None = None


@dataclass(frozen=True)
class TablePolicy:
	"""Hold one policy of a table, as pg_policies describes it."""

	policy_name: str
	role_names: list[str]
	command: str
	using_expression: str | None
	check_expression: str | None


# Matches the comparison of owner_id to that user
OWNER_PATTERN = rf"\(owner_id = {CURRENT_OWNER_ID_PATTERN}\)"

# States the policy that lets an owner read and write its own rows and no others
OWNER_POLICY_RULE = PolicyRule("owner policy", "ALL", OWNER_PATTERN, OWNER_PATTERN)

# States the policy that lets a user read the shares that name them
SHARE_POLICY_RULE = PolicyRule(
	"shared with user policy", "SELECT", rf"\(shared_with_user_id = {CURRENT_OWNER_ID_PATTERN}\)"
)

# States the policy that lets every user read every row of a public table
EVERY_USER_POLICY_RULE = PolicyRule("every user policy", "SELECT", "true")

# States the policy that lets an owner read its own user row and no other
USERS_POLICY_RULE = PolicyRule("owner policy", "SELECT", rf"\(id = {CURRENT_OWNER_ID_PATTERN}\)")


# Return the name of the table that holds the shares of a shared table
def build_shares_table_name(shared_table_name: str) -> str:
	return f"{shared_table_name}{SHARES_TABLE_NAME_SUFFIX}"


# Return the rule for the policy that lets a user read the rows whose owner shared them
def build_shared_row_policy_rule(shared_table_name: str) -> PolicyRule:
	shares_table_pattern = re.escape(build_shares_table_name(shared_table_name))
	return PolicyRule(
		"shared with user policy",
		"SELECT",
		rf"\(\(id, owner_id\) IN \( SELECT {shares_table_pattern}\.\w+_id, "
		rf"{shares_table_pattern}\.owner_id FROM (\w+\.)?{shares_table_pattern} "
		rf"WHERE \({shares_table_pattern}\.shared_with_user_id = {CURRENT_OWNER_ID_PATTERN}\)\)\)",
	)


# Return every policy a table needs, which its table kind decides
def list_policy_rules(table_name: str, row_model: type[TableRow]) -> list[PolicyRule]:
	if table_name == UserRow.table_name:
		return [USERS_POLICY_RULE]

	table_kind = read_table_kind(row_model)
	if table_kind is SharedTableRow:
		return [OWNER_POLICY_RULE, build_shared_row_policy_rule(table_name)]
	if table_kind is ShareTableRow:
		return [OWNER_POLICY_RULE, SHARE_POLICY_RULE]
	if table_kind is OwnedTableRow:
		return [OWNER_POLICY_RULE]
	if table_kind is PublicTableRow:
		return [EVERY_USER_POLICY_RULE]
	return []


# Return whether an expression of a policy is printed the way a pattern of a rule says
def matches_pattern(expression: str | None, pattern: str | None) -> bool:
	if expression is None or pattern is None:
		return expression is None and pattern is None
	return re.fullmatch(pattern, expression) is not None


# Return whether a policy binds row_owner alone, for the command and the rows a rule states
def follows_policy_rule(table_policy: TablePolicy, policy_rule: PolicyRule) -> bool:
	return (
		table_policy.role_names == [ROW_OWNER_ROLE_NAME]
		and table_policy.command == policy_rule.command
		and matches_pattern(table_policy.using_expression, policy_rule.using_pattern)
		and matches_pattern(table_policy.check_expression, policy_rule.check_pattern)
	)


# Return an expression of a policy on one line, since Postgres breaks a long one over several
def join_expression_lines(expression: str | None) -> str | None:
	return None if expression is None else " ".join(expression.split())


# Return every policy of a table
async def read_table_policies(
	database_connection: DatabaseConnection, table_schema: str, table_name: str
) -> list[TablePolicy]:
	cursor = await database_connection.execute(
		"select policyname, roles, cmd, qual, with_check from pg_policies "
		"where schemaname = %s and tablename = %s order by policyname",
		(table_schema, table_name),
	)
	return [
		TablePolicy(
			policy_name=policy["policyname"],
			role_names=policy["roles"],
			command=policy["cmd"],
			using_expression=join_expression_lines(policy["qual"]),
			check_expression=join_expression_lines(policy["with_check"]),
		)
		for policy in await cursor.fetchall()
	]


# ------------------------------------------------------------------
# Rule violations
# ------------------------------------------------------------------


# Return what the row model of a table gets wrong about its table kind
def list_row_model_violations(
	table_name: str, row_model: type[TableRow], row_models: dict[str, type[TableRow]]
) -> list[str]:
	table_kind = read_table_kind(row_model)

	if table_kind is None and table_name != UserRow.table_name:
		return [f"{table_name} has a row model that extends the base row model of no table kind"]

	if table_kind is SharedTableRow:
		shares_table_name = build_shares_table_name(table_name)
		shares_row_model = row_models.get(shares_table_name)
		if shares_row_model is None or read_table_kind(shares_row_model) is not ShareTableRow:
			return [f"{table_name} lacks its shares table {shares_table_name}"]

	if table_kind is ShareTableRow:
		shared_row_model = row_models.get(table_name.removesuffix(SHARES_TABLE_NAME_SUFFIX))
		is_named_after_shared_table = (
			table_name.endswith(SHARES_TABLE_NAME_SUFFIX)
			and shared_row_model is not None
			and read_table_kind(shared_row_model) is SharedTableRow
		)
		if not is_named_after_shared_table:
			return [f"{table_name} holds the shares of no shared table"]

	return []


# Return whether a table enables row level security
async def has_row_level_security(
	database_connection: DatabaseConnection, table_schema: str, table_name: str
) -> bool:
	cursor = await database_connection.execute(
		"select rowsecurity from pg_tables where schemaname = %s and tablename = %s",
		(table_schema, table_name),
	)
	table = await cursor.fetchone()
	return table is not None and table["rowsecurity"]


# Return the policies a table lacks, and the policies it has that no rule of its table kind names
async def list_policy_violations(
	database_connection: DatabaseConnection,
	table_schema: str,
	table_name: str,
	row_model: type[TableRow],
) -> list[str]:
	policy_rules = list_policy_rules(table_name, row_model)
	table_policies = await read_table_policies(database_connection, table_schema, table_name)

	# Report every rule that no policy of the table follows
	violations = [
		f"{table_name} lacks its {policy_rule.policy_title}"
		for policy_rule in policy_rules
		if not any(
			follows_policy_rule(table_policy, policy_rule) for table_policy in table_policies
		)
	]

	# Report every policy that follows no rule, since any one policy can let a row through
	violations.extend(
		f"{table_name} has the policy {table_policy.policy_name}, "
		"which follows no rule of its table kind"
		for table_policy in table_policies
		if not any(follows_policy_rule(table_policy, policy_rule) for policy_rule in policy_rules)
	)
	return violations


# Return the privileges row_owner holds on the rows of a table
async def read_row_owner_privileges(
	database_connection: DatabaseConnection, table_schema: str, table_name: str
) -> list[str]:
	cursor = await database_connection.execute(
		"select privilege from unnest(%s::text[]) as privilege "
		"where has_table_privilege(%s::name, %s::text, privilege) order by privilege",
		(list(ROW_PRIVILEGES), ROW_OWNER_ROLE_NAME, f"{table_schema}.{table_name}"),
	)
	return [privilege["privilege"] for privilege in await cursor.fetchall()]


# Return what a public table grants row_owner beyond reading, which only the backend may do
async def list_grant_violations(
	database_connection: DatabaseConnection,
	table_schema: str,
	table_name: str,
	row_model: type[TableRow],
) -> list[str]:
	if read_table_kind(row_model) is not PublicTableRow:
		return []

	row_owner_privileges = await read_row_owner_privileges(
		database_connection, table_schema, table_name
	)
	if row_owner_privileges == ["SELECT"]:
		return []
	return [
		f"{table_name} grants {ROW_OWNER_ROLE_NAME} {', '.join(row_owner_privileges) or 'nothing'}"
		", where a public table grants SELECT alone"
	]


async def list_table_rule_violations(
	database_connection: DatabaseConnection,
	table_schema: str,
	row_models: dict[str, type[TableRow]],
) -> list[str]:
	"""Return every rule of its table kind that a table of these row models breaks.

	Args:
		database_connection: A database connection that reads the catalog of Postgres.
		table_schema: The schema that holds the tables.
		row_models: The row model of every table to check, keyed by table name.

	Returns:
		One sentence per broken rule, each starting with the name of its table, in the order
		of the table names. The list is empty when every table follows its table kind.
	"""
	violations: list[str] = []
	for table_name, row_model in sorted(row_models.items()):
		# Check what the row model states before reading the table itself
		violations.extend(list_row_model_violations(table_name, row_model, row_models))

		# Check row level security, without which no policy applies
		if not await has_row_level_security(database_connection, table_schema, table_name):
			violations.append(f"{table_name} lacks row level security")

		# Check the policies and the grants of the table kind
		violations.extend(
			await list_policy_violations(database_connection, table_schema, table_name, row_model)
		)
		violations.extend(
			await list_grant_violations(database_connection, table_schema, table_name, row_model)
		)
	return violations
