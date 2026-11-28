<script lang="ts">
	import type { Snippet } from 'svelte';

	import type {
		RunState,
		TaskState,
		ToolCallState,
		ToolCallStatus
	} from '#lib/run_state/run_state.svelte.ts';

	type Props = {
		run_state: RunState;
		// Returns the words that describe a task to the person watching the run
		describe_task: (task: TaskState) => string;
		// Shows what a finished tool call returned, for the tools the page knows how to show
		tool_artifact?: Snippet<[ToolCallState]>;
	};

	let { run_state, describe_task, tool_artifact }: Props = $props();

	const tool_call_status_labels: Record<ToolCallStatus, string> = {
		generating: 'Preparing',
		executing: 'Working',
		completed: 'Done',
		failed: 'Failed',
		not_executed: 'Not run',
		stopped: 'Stopped'
	};
</script>

<!-- List every task that has started, marking the ones still working -->
<ul class="run_activity">
	{#each run_state.tasks as task (task.task_id)}
		<li class="task" class:is_working={!task.is_finished}>
			<span class="marker" aria-hidden="true"></span>
			<span class="task_description">{describe_task(task)}</span>
			<span class="status">{task.is_finished ? 'Done' : 'Working'}</span>

			<!-- List the tool calls of the task, each with its caption and what it returned -->
			{#if task.tool_calls.length > 0}
				<ul class="tool_calls">
					{#each task.tool_calls as tool_call (tool_call.tool_call_id)}
						<li class="tool_call" class:is_working={tool_call.is_in_progress}>
							<span class="tool_call_caption">
								{#if tool_call.tool_call_caption?.caption_emoji}
									<span aria-hidden="true">{tool_call.tool_call_caption.caption_emoji}</span>
								{/if}
								{tool_call.caption_text || tool_call.tool_name}
							</span>
							<span class="status">{tool_call_status_labels[tool_call.status]}</span>

							{#if tool_call.status === 'failed'}
								<p class="tool_call_error">{tool_call.error_message}</p>
							{:else if tool_call.status === 'completed' && tool_artifact}
								<div class="tool_artifact">{@render tool_artifact(tool_call)}</div>
							{/if}
						</li>
					{/each}
				</ul>
			{/if}
		</li>
	{/each}
</ul>

<style>
	.run_activity,
	.tool_calls {
		display: grid;
		gap: var(--space-2);
		padding: 0;
		list-style: none;
	}

	.task {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr) auto;
		align-items: baseline;
		gap: var(--space-2);
		color: var(--color-graphite);
	}

	.task.is_working,
	.tool_call.is_working {
		color: var(--color-ink);
	}

	.marker {
		width: 0.55rem;
		height: 0.55rem;
		border: 1.5px solid var(--color-graphite);
		border-radius: 50%;
		background: var(--color-graphite);
	}

	.task.is_working > .marker {
		border-color: var(--color-ink);
		background: var(--color-highlighter);
	}

	.task_description,
	.tool_call_caption {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.status {
		font-size: var(--size-small);
	}

	/* Put the tool calls under the task description, past the marker */
	.tool_calls {
		grid-column: 2 / -1;
		padding-left: var(--space-3);
		border-left: 1px solid var(--color-rule);
		font-size: var(--size-small);
	}

	.tool_call {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: baseline;
		gap: var(--space-1) var(--space-2);
		color: var(--color-graphite);
	}

	.tool_artifact,
	.tool_call_error {
		grid-column: 1 / -1;
		min-width: 0;
	}

	.tool_call_error {
		color: var(--color-alarm);
		overflow-wrap: anywhere;
	}
</style>
