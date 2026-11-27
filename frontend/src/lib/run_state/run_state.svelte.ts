/* Holds what the page shows for one run, built from its server events in order. */

import { SvelteSet } from 'svelte/reactivity';

import type { ConnectionErrorEvent, ServerEvent } from '#lib/events/events.ts';
import {
	apply_field_event,
	field_path_key,
	type FieldPath,
	type FieldTree
} from '#lib/run_state/field_tree.ts';

export type RunEvent = Exclude<ServerEvent, ConnectionErrorEvent>;
export type RunStatus = 'running' | 'completed' | 'cancelled' | 'failed';

const recent_run_event_limit = 40;

// Holds what one task of a node has produced so far
export class TaskState {
	readonly node_name: string;
	readonly task_id: string;
	task_input = $state<Record<string, unknown> | null>(null);
	is_finished = $state(false);

	// Structured output, rebuilt field by field
	structured_output = $state<FieldTree>({});
	#open_field_path_keys = new SvelteSet<string>();

	// Plain text from a model
	message_text = $state('');
	is_message_open = $state(false);

	constructor(node_name: string, task_id: string) {
		this.node_name = node_name;
		this.task_id = task_id;
	}

	// Return whether the field at this path has started but not finished
	is_field_open(field_path: FieldPath): boolean {
		return this.#open_field_path_keys.has(field_path_key(field_path));
	}

	// Record that a field started or finished
	set_field_open(field_path: FieldPath, is_open: boolean): void {
		if (is_open) this.#open_field_path_keys.add(field_path_key(field_path));
		else this.#open_field_path_keys.delete(field_path_key(field_path));
	}
}

export class RunState {
	readonly run_id: string;
	status = $state<RunStatus>('running');
	last_sequence = $state(0);
	tasks = $state<TaskState[]>([]);
	graph_output = $state<Record<string, unknown> | null>(null);
	error_message = $state<string | null>(null);
	recent_run_events = $state<RunEvent[]>([]);

	constructor(run_id: string) {
		this.run_id = run_id;
	}

	// Return the tasks of one node, in the order they started
	tasks_of_node(node_name: string): TaskState[] {
		return this.tasks.filter((task) => task.node_name === node_name);
	}

	// Apply one run event, skipping any that a replay delivers a second time
	apply(run_event: RunEvent): void {
		if (run_event.sequence <= this.last_sequence) return;
		this.last_sequence = run_event.sequence;
		this.recent_run_events = [...this.recent_run_events, run_event].slice(-recent_run_event_limit);

		switch (run_event.type) {
			case 'run-start':
				break;
			case 'run-finish':
				this.status = run_event.data.run_status;
				this.graph_output = run_event.data.graph_output;
				this.#close_open_tasks();
				break;
			case 'run-error':
				this.status = 'failed';
				this.error_message = run_event.data.error_message;
				this.#close_open_tasks();
				break;
			case 'node-start':
				this.#find_or_add_task(run_event.data).task_input = run_event.data.task_input;
				break;
			case 'node-finish':
				this.#find_or_add_task(run_event.data).is_finished = true;
				break;
			case 'message-start':
				this.#find_or_add_task(run_event.data).is_message_open = true;
				break;
			case 'message-delta':
				this.#find_or_add_task(run_event.data).message_text += run_event.data.message_delta;
				break;
			case 'message-finish': {
				const task = this.#find_or_add_task(run_event.data);
				task.message_text = run_event.data.message_text;
				task.is_message_open = false;
				break;
			}
			case 'field-start':
			case 'field-delta':
			case 'field-finish': {
				const task = this.#find_or_add_task(run_event.data);
				apply_field_event(task.structured_output, run_event);
				if (run_event.type !== 'field-delta') {
					task.set_field_open(run_event.data.field_path, run_event.type === 'field-start');
				}
				break;
			}
		}
	}

	// Return the task an event belongs to, adding it when this is its first event
	#find_or_add_task(task_data: { node_name: string; task_id: string }): TaskState {
		const known_task = this.tasks.find((task) => task.task_id === task_data.task_id);
		if (known_task) return known_task;

		this.tasks.push(new TaskState(task_data.node_name, task_data.task_id));
		return this.tasks[this.tasks.length - 1];
	}

	// Stop showing tasks as working once the run itself has ended
	#close_open_tasks(): void {
		for (const task of this.tasks) {
			task.is_finished = true;
			task.is_message_open = false;
		}
	}
}
