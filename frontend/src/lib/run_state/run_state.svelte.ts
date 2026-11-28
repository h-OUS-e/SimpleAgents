/* Holds what the page shows for one run, built from its server events in order. */

import { SvelteSet } from 'svelte/reactivity';

import type { ConnectionErrorEvent, ServerEvent, ToolCallCaption } from '#lib/events/events.ts';
import {
	apply_field_event,
	field_path_key,
	type FieldPath,
	type FieldTree
} from '#lib/run_state/field_tree.ts';

export type RunEvent = Exclude<ServerEvent, ConnectionErrorEvent>;
export type RunStatus = 'running' | 'completed' | 'cancelled' | 'failed';

export type ToolCallStatus =
	// The model is still writing the tool input
	| 'generating'
	// The tool has started
	| 'executing'
	// The tool finished
	| 'completed'
	// The tool reported an error
	| 'failed'
	// The task ended before the tool started, as when the tool call limit blocks it
	| 'not_executed'
	// The run ended while the tool was executing
	| 'stopped';

const recent_run_event_limit = 40;

// Names the tool argument that holds a caption the model wrote, matching the backend
const tool_call_caption_argument = 'tool_call_caption';

// Holds what one tool call of a task has produced so far
export class ToolCallState {
	readonly tool_call_id: string;
	readonly tool_name: string;
	status = $state<ToolCallStatus>('generating');

	// Tool input, rebuilt field by field until `tool-start` delivers it complete
	tool_input = $state<FieldTree>({});
	tool_call_caption = $state<ToolCallCaption | null>(null);
	tool_artifact = $state<Record<string, unknown> | null>(null);
	error_message = $state<string | null>(null);

	// Holds the caption text to show: the one `tool-start` settled, else the one being written
	readonly caption_text = $derived.by(() => {
		if (this.tool_call_caption) return this.tool_call_caption.caption_text;
		const written_caption = this.tool_input[tool_call_caption_argument] as
			{ caption_text?: string } | null | undefined;
		return written_caption?.caption_text ?? '';
	});

	constructor(tool_call_id: string, tool_name: string) {
		this.tool_call_id = tool_call_id;
		this.tool_name = tool_name;
	}

	// Return whether the tool call can still change
	get is_in_progress(): boolean {
		return this.status === 'generating' || this.status === 'executing';
	}
}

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

	// Tool calls, in the order the model began writing them
	tool_calls = $state<ToolCallState[]>([]);

	constructor(node_name: string, task_id: string) {
		this.node_name = node_name;
		this.task_id = task_id;
	}

	// Return the tool call an event belongs to, adding it when this is its first event
	find_or_add_tool_call(tool_call_id: string, tool_name: string): ToolCallState {
		const known_tool_call = this.tool_calls.find(
			(tool_call) => tool_call.tool_call_id === tool_call_id
		);
		if (known_tool_call) return known_tool_call;

		this.tool_calls.push(new ToolCallState(tool_call_id, tool_name));
		return this.tool_calls[this.tool_calls.length - 1];
	}

	// Mark the task finished and settle every tool call that can no longer change
	finish(): void {
		this.is_finished = true;
		this.is_message_open = false;
		for (const tool_call of this.tool_calls) {
			if (tool_call.status === 'generating') tool_call.status = 'not_executed';
			else if (tool_call.status === 'executing') tool_call.status = 'stopped';
		}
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
				this.#find_or_add_task(run_event.data).finish();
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

				// Add a field of a tool input to its tool call, not to the structured output
				const { tool_call_id, tool_name } = run_event.data;
				if (tool_call_id !== null) {
					const tool_call = task.find_or_add_tool_call(tool_call_id, tool_name ?? '');
					apply_field_event(tool_call.tool_input, run_event);
					break;
				}

				apply_field_event(task.structured_output, run_event);
				if (run_event.type !== 'field-delta') {
					task.set_field_open(run_event.data.field_path, run_event.type === 'field-start');
				}
				break;
			}
			case 'tool-start': {
				const tool_call = this.#find_or_add_tool_call(run_event.data);
				tool_call.status = 'executing';
				tool_call.tool_input = run_event.data.tool_input as FieldTree;
				tool_call.tool_call_caption = run_event.data.tool_call_caption;
				break;
			}
			case 'tool-finish': {
				const tool_call = this.#find_or_add_tool_call(run_event.data);
				tool_call.status = 'completed';
				tool_call.tool_artifact = run_event.data.tool_artifact;
				break;
			}
			case 'tool-error': {
				const tool_call = this.#find_or_add_tool_call(run_event.data);
				tool_call.status = 'failed';
				tool_call.error_message = run_event.data.error_message;
				break;
			}
		}
	}

	// Return the tool call a tool event belongs to, adding its task and itself when missing
	#find_or_add_tool_call(tool_call_data: {
		node_name: string;
		task_id: string;
		tool_call_id: string;
		tool_name: string;
	}): ToolCallState {
		return this.#find_or_add_task(tool_call_data).find_or_add_tool_call(
			tool_call_data.tool_call_id,
			tool_call_data.tool_name
		);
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
		for (const task of this.tasks) task.finish();
	}
}
