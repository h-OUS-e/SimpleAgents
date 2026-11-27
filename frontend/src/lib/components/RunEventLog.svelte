<script lang="ts">
	import type { RunEvent, RunState } from '#lib/run_state/run_state.svelte.ts';

	type Props = {
		run_state: RunState;
	};

	let { run_state }: Props = $props();

	// Return the part of a run event that says where it came from
	function describe_source(run_event: RunEvent): string {
		if (!('node_name' in run_event.data)) return '';
		if ('field_path' in run_event.data) {
			return `${run_event.data.node_name} ${run_event.data.field_path.join('.')}`;
		}
		return run_event.data.node_name;
	}
</script>

<!-- Show the most recent run events, newest first, behind a toggle -->
<details class="run_event_log">
	<summary>{run_state.last_sequence} server events</summary>
	<ol>
		{#each run_state.recent_run_events.toReversed() as run_event (run_event.sequence)}
			<li>
				<span class="sequence">{run_event.sequence}</span>
				<span>{run_event.type}</span>
				<span class="source">{describe_source(run_event)}</span>
			</li>
		{/each}
	</ol>
</details>

<style>
	.run_event_log {
		font-size: var(--size-small);
		color: var(--color-graphite);
	}

	summary {
		cursor: pointer;
		font-variant-numeric: tabular-nums;
	}

	ol {
		display: grid;
		gap: var(--space-1);
		max-height: 16rem;
		margin-top: var(--space-2);
		padding: 0;
		overflow-y: auto;
		list-style: none;
	}

	li {
		display: grid;
		grid-template-columns: 2.5rem 7.5rem 1fr;
		gap: var(--space-2);
	}

	.sequence {
		font-variant-numeric: tabular-nums;
		text-align: right;
	}

	.source {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
</style>
