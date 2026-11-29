/* Reads and deletes the threads and runs the backend saved, over its HTTP routes. */

import { backend_url } from '#lib/config.ts';

export type SavedRunStatus = 'in_progress' | 'completed' | 'cancelled' | 'failed';

// Describes a saved run, matching `SavedRun` in the backend
export type SavedRun = {
	run_id: string;
	thread_id: string;
	run_status: SavedRunStatus;
	graph_input: Record<string, unknown>;
	graph_output: Record<string, unknown> | null;
	error_message: string | null;
	created_at: string;
	updated_at: string;
};

// Describes a saved thread, matching `SavedThread` in the backend
export type SavedThread = {
	thread_id: string;
	graph_name: string;
	created_at: string;
	updated_at: string;
	latest_run: SavedRun | null;
};

// Call an HTTP route of the backend and fail with the reason the backend gives
async function request_backend(path: string, method: 'GET' | 'DELETE' = 'GET'): Promise<Response> {
	const response = await fetch(`${backend_url}${path}`, { method });
	if (response.ok) return response;

	const error_body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
	const reason =
		typeof error_body?.detail === 'string' ? error_body.detail : `status ${response.status}`;
	throw new Error(reason);
}

// Return the saved threads of one graph, the one used last first
export async function list_threads(graph_name: string): Promise<SavedThread[]> {
	const response = await request_backend(`/threads?graph_name=${encodeURIComponent(graph_name)}`);
	return (await response.json()) as SavedThread[];
}

// Return the saved runs of a thread, the newest first
export async function list_runs(thread_id: string): Promise<SavedRun[]> {
	const response = await request_backend(`/threads/${thread_id}/runs`);
	return (await response.json()) as SavedRun[];
}

// Delete a saved thread together with its runs and its checkpoints
export async function delete_thread(thread_id: string): Promise<void> {
	await request_backend(`/threads/${thread_id}`, 'DELETE');
}
