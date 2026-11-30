"""Check that no graph, tool, middleware or port imports the database package."""

import ast
from pathlib import Path

import pytest

APP_PATH = Path(__file__).resolve().parents[2] / "app"
DATABASE_PACKAGE_NAME = "app.database"

# Lists the folders whose code reaches stored data only through graph input or a port
DATABASE_FREE_FOLDER_NAMES = ["graphs", "tools", "middleware", "ports"]


# Return the name of every module a Python file imports
def read_imported_module_names(module_path: Path) -> set[str]:
	module_names: set[str] = set()
	for node in ast.walk(ast.parse(module_path.read_text(encoding="utf-8"))):
		if isinstance(node, ast.Import):
			module_names.update(alias.name for alias in node.names)
		elif isinstance(node, ast.ImportFrom) and node.module is not None:
			module_names.add(node.module)
	return module_names


@pytest.mark.parametrize("folder_name", DATABASE_FREE_FOLDER_NAMES)
def test_folder_imports_nothing_from_the_database_package(folder_name: str) -> None:
	importing_module_paths = [
		str(module_path.relative_to(APP_PATH))
		for module_path in sorted((APP_PATH / folder_name).rglob("*.py"))
		if any(
			module_name == DATABASE_PACKAGE_NAME
			or module_name.startswith(f"{DATABASE_PACKAGE_NAME}.")
			for module_name in read_imported_module_names(module_path)
		)
	]

	assert importing_module_paths == []
