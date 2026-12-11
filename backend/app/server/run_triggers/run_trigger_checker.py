"""Start the runs that run triggers find due, when runs are checked and each time a timer ticks."""

import asyncio
import logging
from collections.abc import Coroutine, Mapping, Sequence
from typing import Any, get_args
from uuid import UUID

from pydantic import ValidationError

from app.database.tables.table_row import create_row_id
from app.graphs.graph_definition import GraphDefinition
from app.server.run_triggers.run_trigger import RunTrigger, RunTriggerCheckMoment
from app.server.runs.run import Run
from app.server.runs.run_registry import RunRegistry
from app.server.server_dependencies import ServerDependencies
from app.settings import RunSettings

logger = logging.getLogger(__name__)


class RunTriggerError(ValueError):
	"""Report a run trigger the server cannot serve, which stops the server when it starts."""


def check_run_triggers(
	run_triggers: Sequence[RunTrigger], graph_definitions: Mapping[str, GraphDefinition]
) -> None:
	"""Refuse run triggers the server cannot serve, so a misnamed graph stops the server at once.

	Args:
		run_triggers: The run triggers the server checks.
		graph_definitions: Every graph the server can run, keyed by graph name.

	Raises:
		RunTriggerError: A run trigger names a graph the server cannot run or a moment of a
			run the server never checks, two run triggers start the same graph, or a started
			graph refuses an empty graph input.
	"""
	check_moments = get_args(RunTriggerCheckMoment)
	started_graph_names: set[str] = set()
	for run_trigger in run_triggers:
		run_trigger_name = type(run_trigger).__name__

		# Refuse a graph the server cannot run, since its name is likely misspelled
		for graph_name in (run_trigger.graph_name, run_trigger.checked_after_graph_name):
			if graph_name not in graph_definitions:
				raise RunTriggerError(
					f"{run_trigger_name} names the graph '{graph_name}', which the server "
					f"cannot run. The graphs are: {', '.join(sorted(graph_definitions))}."
				)

		# Refuse a moment the server never checks, since no run would make it check the run trigger
		if run_trigger.checked_when not in check_moments:
			raise RunTriggerError(
				f"{run_trigger_name} sets checked_when to {run_trigger.checked_when!r}, which "
				f"is no moment of a run the server checks. The moments are: "
				f"{', '.join(check_moments)}."
			)

		# Refuse a second run trigger of the same graph, since a graph has at most one
		if run_trigger.graph_name in started_graph_names:
			raise RunTriggerError(f"the graph '{run_trigger.graph_name}' has two run triggers")
		started_graph_names.add(run_trigger.graph_name)

		# Refuse a graph whose graph input schema needs a field, since a triggered run sends none
		graph_input_schema = graph_definitions[run_trigger.graph_name].graph_input_schema
		try:
			graph_input_schema.model_validate({})
		except ValidationError as validation_error:
			raise RunTriggerError(
				f"{run_trigger_name} starts the graph '{run_trigger.graph_name}', whose graph "
				f"input schema refuses the empty graph input of a triggered run: "
				f"{validation_error}"
			) from validation_error


class RunTriggerChecker:
	"""Check every run trigger at its moment of a run and on each timer tick.

	One checker serves every run trigger. A run trigger has at most one run it started in
	progress per owner. A check skipped for an owner whose triggered run is in progress is made
	once that run has finished, so a run that fell due in the meantime starts right away. The
	timer lives in memory, so a run that falls due while the server is stopped starts at the
	first tick after the server starts again.
	"""

	def __init__(
		self,
		run_registry: RunRegistry,
		server_dependencies: ServerDependencies,
		run_settings: RunSettings,
	) -> None:
		self._run_registry = run_registry
		self._server_dependencies = server_dependencies
		self._timer_interval_seconds = run_settings.run_trigger_timer_interval_seconds
		self._run_triggers = tuple(server_dependencies.run_triggers)
		check_run_triggers(self._run_triggers, server_dependencies.graph_definitions)

		# Holds the id of each triggered run in progress, keyed by its graph name and owner id
		self._triggered_run_ids: dict[tuple[str, UUID], UUID] = {}

		# Holds the graph name and owner id of each triggered run a check was skipped for
		self._skipped_check_run_keys: set[tuple[str, UUID]] = set()

		# Holds the timer and every check in progress, which stopping the server cancels
		self._timer: asyncio.Task[None] | None = None
		self._checks: set[asyncio.Task[None]] = set()
		self._is_stopped = False

	# ------------------------------------------------------------------
	# Control
	# ------------------------------------------------------------------

	# Check run triggers at both moments of every run, and start the timer when one exists
	def start(self) -> None:
		self._run_registry.on_run_graph_input_adapted(self._check_after_graph_input_adapted)
		self._run_registry.on_run_finished(self._check_after_run)
		if self._run_triggers:
			self._timer = asyncio.create_task(self._tick(), name="run-trigger-timer")

	# Stop the timer and every check in progress, so no run starts while the server stops
	async def stop(self) -> None:
		self._is_stopped = True
		tasks = list(self._checks)
		if self._timer is not None:
			tasks.append(self._timer)

		for task in tasks:
			task.cancel()
		await asyncio.gather(*tasks, return_exceptions=True)

	# ------------------------------------------------------------------
	# Checks
	# ------------------------------------------------------------------

	# Check the run triggers that wait for the graph input of a run of this graph, for its owner
	def _check_after_graph_input_adapted(self, run: Run) -> None:
		self._check_run_triggers(run, "graph_input_adapted")

	# Check the run triggers of the graph of a run that ended, in any status, for its owner
	def _check_after_run(self, run: Run) -> None:
		# Forget a triggered run that ended, so its run trigger may start the next one
		run_key = (run.graph_name, run.owner_id)
		has_skipped_check = False
		if self._triggered_run_ids.get(run_key) == run.run_id:
			del self._triggered_run_ids[run_key]
			has_skipped_check = run_key in self._skipped_check_run_keys
			self._skipped_check_run_keys.discard(run_key)

		self._check_run_triggers(run, "run_finished", has_skipped_check=has_skipped_check)

	def _check_run_triggers(
		self, run: Run, check_moment: RunTriggerCheckMoment, *, has_skipped_check: bool = False
	) -> None:
		"""Check every run trigger that this moment of a run concerns, for the owner of the run.

		Args:
			run: The run that reached the moment.
			check_moment: The moment of the run, which a run trigger names in `checked_when`.
			has_skipped_check: Whether the run is a triggered run that a check was skipped for
				while it was in progress, which makes its own run trigger checked too.
		"""
		if self._is_stopped:
			return

		for run_trigger in self._run_triggers:
			# Check a run trigger that names the graph of the run and this moment of it
			is_checked_at_moment = (
				run_trigger.checked_after_graph_name == run.graph_name
				and run_trigger.checked_when == check_moment
			)

			# Check the run trigger that started the run, when a check was skipped during the run
			is_skipped_check_owed = has_skipped_check and run_trigger.graph_name == run.graph_name

			if is_checked_at_moment or is_skipped_check_owed:
				self._start_check(self._start_run_if_due(run_trigger, run.owner_id))

	# Run a check in the background, keeping it until it ends so stopping the server can cancel it
	def _start_check(self, check: Coroutine[Any, Any, None]) -> None:
		check_task = asyncio.create_task(check)
		self._checks.add(check_task)
		check_task.add_done_callback(self._checks.discard)

	# Start a run of the run trigger for one owner when it says a run is due, logging any failure
	async def _start_run_if_due(self, run_trigger: RunTrigger, owner_id: UUID) -> None:
		if self._has_triggered_run(run_trigger, owner_id):
			self._skip_check(run_trigger, owner_id)
			return

		try:
			if await run_trigger.is_run_due(
				owner_id, server_dependencies=self._server_dependencies
			):
				await self._start_triggered_run(run_trigger, owner_id)
		except Exception:
			logger.exception(
				"run trigger of graph %s could not start a run for owner %s",
				run_trigger.graph_name,
				owner_id,
			)

	# Ask every run trigger for the owners who have a run due, each time the timer ticks
	async def _tick(self) -> None:
		while True:
			await asyncio.sleep(self._timer_interval_seconds)
			for run_trigger in self._run_triggers:
				await self._start_due_runs(run_trigger)

	# Start a run of the run trigger for every owner it lists as due, logging any failure
	async def _start_due_runs(self, run_trigger: RunTrigger) -> None:
		try:
			due_owner_ids = await run_trigger.list_due_owner_ids(
				server_dependencies=self._server_dependencies
			)
		except Exception:
			logger.exception(
				"run trigger of graph %s could not list the owners with a run due",
				run_trigger.graph_name,
			)
			return

		# Start the run of each owner on its own, so one that fails leaves the others to start
		for owner_id in due_owner_ids:
			if self._has_triggered_run(run_trigger, owner_id):
				self._skip_check(run_trigger, owner_id)
				continue
			try:
				await self._start_triggered_run(run_trigger, owner_id)
			except Exception:
				logger.exception(
					"run trigger of graph %s could not start a run for owner %s",
					run_trigger.graph_name,
					owner_id,
				)

	# ------------------------------------------------------------------
	# Triggered runs
	# ------------------------------------------------------------------

	# Return whether a run this run trigger started for the owner is still in progress
	def _has_triggered_run(self, run_trigger: RunTrigger, owner_id: UUID) -> bool:
		return (run_trigger.graph_name, owner_id) in self._triggered_run_ids

	# Remember a check skipped for a triggered run in progress, which is made once that run finishes
	def _skip_check(self, run_trigger: RunTrigger, owner_id: UUID) -> None:
		self._skipped_check_run_keys.add((run_trigger.graph_name, owner_id))

	# Start a run of the run trigger for one owner, which the run registry may refuse
	async def _start_triggered_run(self, run_trigger: RunTrigger, owner_id: UUID) -> None:
		graph_name = run_trigger.graph_name
		run_history = self._server_dependencies.run_history

		# Continue the thread of the graph the owner used last, or create one on the first run
		saved_threads = await run_history.list_threads(owner_id, graph_name)
		thread_id = saved_threads[0].thread_id if saved_threads else create_row_id()

		# Check again, since another check may have started a run while this one waited
		if self._is_stopped or self._has_triggered_run(run_trigger, owner_id):
			return

		# Start the run from an empty graph input, which its graph adapter fills
		graph_definition = self._server_dependencies.graph_definitions[graph_name]
		graph_input = graph_definition.graph_input_schema.model_validate({}).model_dump()
		run = self._run_registry.start_run(
			create_row_id(),
			graph_definition,
			self._server_dependencies.graph_adapters[graph_name],
			thread_id,
			graph_input,
			owner_id,
		)
		self._triggered_run_ids[(graph_name, owner_id)] = run.run_id
