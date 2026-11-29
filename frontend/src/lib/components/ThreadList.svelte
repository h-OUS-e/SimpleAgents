<script lang="ts">
	import type { SavedRunStatus, SavedThread } from '#lib/run_history/run_history.ts';

	type Props = {
		threads: SavedThread[];
		// Names the thread the page has open, which the list marks
		open_thread_id: string | null;
		// Returns the words that tell a thread apart for the person reading the list
		describe_thread: (thread: SavedThread) => string;
		// Keeps the person from opening or deleting a thread, as while a run is in progress
		is_disabled: boolean;
		on_open: (thread: SavedThread) => void;
		on_delete: (thread: SavedThread) => void;
	};

	let { threads, open_thread_id, describe_thread, is_disabled, on_open, on_delete }: Props =
		$props();

	const run_status_labels: Record<SavedRunStatus, string> = {
		in_progress: 'Working',
		completed: 'Done',
		cancelled: 'Stopped',
		failed: 'Failed'
	};

	// Return the day a thread was last used and how its latest run ended, as one short line
	function describe_last_use(thread: SavedThread): string {
		const last_use_day = new Date(thread.updated_at).toLocaleDateString(undefined, {
			day: 'numeric',
			month: 'short'
		});
		if (!thread.latest_run) return last_use_day;
		return `${last_use_day} · ${run_status_labels[thread.latest_run.run_status]}`;
	}
</script>

<!-- List the saved threads, each with what it is about, how its latest run ended, and a way to delete it -->
<ul class="thread_list">
	{#each threads as thread (thread.thread_id)}
		<li class="thread" class:is_open={thread.thread_id === open_thread_id}>
			<button
				type="button"
				class="thread_open"
				disabled={is_disabled}
				onclick={() => on_open(thread)}
			>
				<span class="thread_description">{describe_thread(thread)}</span>
				<span class="thread_details">{describe_last_use(thread)}</span>
			</button>
			<button
				type="button"
				class="thread_delete"
				disabled={is_disabled}
				aria-label={`Delete ${describe_thread(thread)}`}
				onclick={() => on_delete(thread)}
			>
				Delete
			</button>
		</li>
	{/each}
</ul>

<style>
	.thread_list {
		display: grid;
		gap: var(--space-1);
		padding: 0;
		list-style: none;
	}

	.thread {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: center;
		gap: var(--space-2);
		padding-left: var(--space-2);
		border-left: 3px solid transparent;
	}

	.thread.is_open {
		border-left-color: var(--color-highlighter);
	}

	button {
		border: none;
		background: transparent;
		cursor: pointer;
	}

	button:disabled {
		color: var(--color-graphite);
		cursor: not-allowed;
	}

	.thread_open {
		display: grid;
		gap: 0;
		padding: var(--space-1) 0;
		text-align: left;
	}

	.thread_description {
		overflow: hidden;
		font-weight: 600;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.thread_details,
	.thread_delete {
		color: var(--color-graphite);
		font-size: var(--size-small);
	}

	.thread_delete:hover:not(:disabled) {
		color: var(--color-alarm);
	}
</style>
