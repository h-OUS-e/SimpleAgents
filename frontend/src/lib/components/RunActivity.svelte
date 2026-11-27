<script lang="ts">
	import type { RunState, TaskState } from '#lib/run_state/run_state.svelte.ts';

	type Props = {
		run_state: RunState;
		// Returns the words that describe a task to the person watching the run
		describe_task: (task: TaskState) => string;
	};

	let { run_state, describe_task }: Props = $props();
</script>

<!-- List every task that has started, marking the ones still working -->
<ul class="run_activity">
	{#each run_state.tasks as task (task.task_id)}
		<li class:is_working={!task.is_finished}>
			<span class="marker" aria-hidden="true"></span>
			<span class="task_description">{describe_task(task)}</span>
			<span class="task_status">{task.is_finished ? 'Done' : 'Working'}</span>
		</li>
	{/each}
</ul>

<style>
	.run_activity {
		display: grid;
		gap: var(--space-2);
		padding: 0;
		list-style: none;
	}

	li {
		display: grid;
		grid-template-columns: auto 1fr auto;
		align-items: baseline;
		gap: var(--space-2);
		color: var(--color-graphite);
	}

	li.is_working {
		color: var(--color-ink);
	}

	.marker {
		width: 0.55rem;
		height: 0.55rem;
		border: 1.5px solid var(--color-graphite);
		border-radius: 50%;
		background: var(--color-graphite);
	}

	.is_working .marker {
		border-color: var(--color-ink);
		background: var(--color-highlighter);
	}

	.task_description {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.task_status {
		font-size: var(--size-small);
	}
</style>
