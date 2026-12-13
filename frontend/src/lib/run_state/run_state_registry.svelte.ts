/* Starts runs over the connection and routes each server event to the state of its run. */

import { SvelteMap } from 'svelte/reactivity';

import type { Connection } from '#lib/connection/connection.svelte.ts';
import type { ServerEvent } from '#lib/events/events.ts';
import { RunState } from '#lib/run_state/run_state.svelte.ts';

export class RunStateRegistry {
	connection_error_message = $state<string | null>(null);

	#connection: Connection;
	#run_states = new SvelteMap<string, RunState>();
	#stop_listening: (() => void)[];

	constructor(connection: Connection) {
		this.#connection = connection;
		this.#stop_listening = [
			connection.on_server_event((server_event) => this.#route_server_event(server_event)),
			connection.on_open(() => this.#replay_running_runs())
		];
	}

	// Stop listening to the connection
	destroy(): void {
		for (const stop_listening of this.#stop_listening) stop_listening();
	}

	// Start a run of a graph on a thread and return the state the page reads
	create_run(
		graph_name: string,
		thread_id: string,
		graph_input: Record<string, unknown>
	): RunState {
		const run_state = new RunState(crypto.randomUUID());
		this.#run_states.set(run_state.run_id, run_state);
		this.connection_error_message = null;
		this.#connection.send({
			type: 'run-create',
			run_id: run_state.run_id,
			data: { graph_name, thread_id, graph_input }
		});
		return run_state;
	}

	// Stop a run where it is
	cancel_run(run_id: string): void {
		this.#connection.send({ type: 'run-cancel', run_id, data: {} });
	}

	// Send guidance that each agent of the run reads before its next model call
	steer_run(run_id: string, steer_text: string): void {
		this.#connection.send({ type: 'run-steer', run_id, data: { steer_text } });
	}

	// Hold a run that waits, unless the connection is closed, since a hold that arrives late is worthless
	hold_run(run_id: string): void {
		if (this.#connection.status !== 'open') return;
		this.#connection.send({ type: 'run-hold', run_id, data: {} });
	}

	// Apply a server event to its run, or keep its message when it reports a connection error
	#route_server_event(server_event: ServerEvent): void {
		if (server_event.type === 'connection-error') {
			this.connection_error_message = server_event.data.error_message;
			return;
		}
		this.#run_states.get(server_event.run_id)?.apply(server_event);
	}

	// Ask for the run events each running run missed while the connection was closed
	#replay_running_runs(): void {
		for (const run_state of this.#run_states.values()) {
			if (run_state.status !== 'running') continue;
			this.#connection.send({
				type: 'run-replay',
				run_id: run_state.run_id,
				data: { after_sequence: run_state.last_sequence }
			});
		}
	}
}
