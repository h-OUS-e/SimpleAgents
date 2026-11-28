<script lang="ts">
	import { onMount } from 'svelte';

	import RunActivity from '#lib/components/RunActivity.svelte';
	import RunEventLog from '#lib/components/RunEventLog.svelte';
	import SearchWebHits from '#lib/components/SearchWebHits.svelte';
	import { connection_url } from '#lib/config.ts';
	import { Connection } from '#lib/connection/connection.svelte.ts';
	import type { RunState, TaskState, ToolCallState } from '#lib/run_state/run_state.svelte.ts';
	import { RunStateRegistry } from '#lib/run_state/run_state_registry.svelte.ts';
	import { search_web_tool_name } from '#lib/tools/search_web.ts';

	import ArticleManuscript from './ArticleManuscript.svelte';
	import { planner_node_name, writer_node_name, type ArticleOutline } from './article_outline';

	const article_graph_name = 'article';

	const connection = new Connection(connection_url);
	const run_state_registry = new RunStateRegistry(connection);

	// Keep one thread for the page, so every run continues the same conversation
	const thread_id = crypto.randomUUID();

	let topic = $state('');
	let steer_text = $state('');
	let run_state = $state<RunState | null>(null);
	let has_copied_article = $state(false);

	const is_running = $derived(run_state?.status === 'running');
	const article_text = $derived(run_state?.graph_output?.article_text as string | undefined);

	onMount(() => {
		connection.open();
		return () => {
			run_state_registry.destroy();
			connection.close();
		};
	});

	// Start a run of the article graph for the topic in the form
	function write_article(submit_event: SubmitEvent): void {
		submit_event.preventDefault();
		if (!topic.trim() || is_running) return;
		has_copied_article = false;
		run_state = run_state_registry.create_run(article_graph_name, thread_id, {
			topic: topic.trim()
		});
	}

	// Send the guidance in the form to the run in progress
	function send_guidance(submit_event: SubmitEvent): void {
		submit_event.preventDefault();
		if (!run_state || !steer_text.trim()) return;
		run_state_registry.steer_run(run_state.run_id, steer_text.trim());
		steer_text = '';
	}

	// Copy the article that the assemble node put together
	async function copy_article(): Promise<void> {
		if (!article_text) return;
		await navigator.clipboard.writeText(article_text);
		has_copied_article = true;
	}

	// Describe a task of the article graph in the words of the person watching
	function describe_task(task: TaskState): string {
		if (task.node_name === planner_node_name) return 'Planning the outline';
		if (task.node_name !== writer_node_name) return 'Assembling the article';

		const planner_task = run_state?.tasks_of_node(planner_node_name).at(0);
		const outline = (planner_task?.structured_output ?? {}) as ArticleOutline;
		const section_index = task.task_input?.section_index as number | undefined;
		const heading =
			section_index === undefined ? undefined : outline.sections?.[section_index]?.heading;
		return heading ? `Writing "${heading}"` : 'Writing a section';
	}
</script>

<svelte:head>
	<title>Article writer</title>
</svelte:head>

<div class="desk">
	<aside class="controls">
		<header>
			<p class="product_name">Article writer</p>
			<p class="product_summary">
				One agent plans the outline, searching the web for facts it is unsure of. Then one writer
				per section drafts at the same time.
			</p>
		</header>

		<!-- Ask for a topic and start or stop the run -->
		<form class="control_form" onsubmit={write_article}>
			<label for="topic">Topic</label>
			<input
				id="topic"
				bind:value={topic}
				placeholder="Why cities flood after short storms"
				autocomplete="off"
				disabled={is_running}
			/>
			{#if is_running && run_state}
				<button
					type="button"
					class="secondary"
					onclick={() => run_state && run_state_registry.cancel_run(run_state.run_id)}
				>
					Stop writing
				</button>
			{:else}
				<button type="submit" disabled={!topic.trim()}>Write article</button>
			{/if}
		</form>

		<!-- Let the person steer the run while it is in progress -->
		{#if is_running}
			<form class="control_form" onsubmit={send_guidance}>
				<label for="steer_text">Guidance for the writers</label>
				<input
					id="steer_text"
					bind:value={steer_text}
					placeholder="Write for ten-year-olds"
					autocomplete="off"
				/>
				<button type="submit" class="secondary" disabled={!steer_text.trim()}>Send guidance</button>
				<p class="hint">Reaches every writer that has not started its section yet.</p>
			</form>
		{/if}

		<!-- Report what the run is doing and how it ended -->
		{#if run_state}
			<section class="run_report" aria-live="polite">
				<RunActivity {run_state} {describe_task}>
					<!-- Show the hits of a finished web search as links -->
					{#snippet tool_artifact(tool_call: ToolCallState)}
						{#if tool_call.tool_name === search_web_tool_name}
							<SearchWebHits tool_artifact={tool_call.tool_artifact} />
						{/if}
					{/snippet}
				</RunActivity>

				{#if run_state.status === 'failed'}
					<p class="problem">The run stopped with an error: {run_state.error_message}</p>
				{:else if run_state.status === 'cancelled'}
					<p class="hint">Writing stopped. Sections that were not finished stay as they are.</p>
				{:else if article_text}
					<button type="button" class="secondary" onclick={copy_article}>
						{has_copied_article ? 'Article copied' : 'Copy article'}
					</button>
				{/if}

				<RunEventLog {run_state} />
			</section>
		{/if}

		{#if run_state_registry.connection_error_message}
			<p class="problem">
				The server refused a request: {run_state_registry.connection_error_message}
			</p>
		{/if}

		<p class="connection_status" class:is_open={connection.status === 'open'}>
			{#if connection.status === 'open'}
				Connected to the server
			{:else if connection.status === 'reconnecting'}
				Connection lost. Reconnecting, and the run keeps going on the server.
			{:else}
				Connecting to the server
			{/if}
		</p>
	</aside>

	<main class="sheet">
		{#if run_state}
			<ArticleManuscript {run_state} />
		{:else}
			<p class="empty_sheet">
				Enter a topic. The outline appears here one field at a time, then every section is written
				at once.
			</p>
		{/if}
	</main>
</div>

<style>
	.desk {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: var(--space-8);
		min-height: 100vh;
		padding: var(--space-6) var(--space-4);
	}

	.controls {
		display: grid;
		align-content: start;
		gap: var(--space-6);
	}

	.product_name {
		font-size: 1.25rem;
		font-weight: 700;
		letter-spacing: -0.01em;
	}

	.product_summary,
	.hint {
		color: var(--color-graphite);
	}

	.product_summary {
		margin-top: var(--space-1);
	}

	.hint {
		font-size: var(--size-small);
	}

	.control_form {
		display: grid;
		gap: var(--space-2);
	}

	label {
		font-weight: 600;
	}

	input {
		width: 100%;
		padding: var(--space-2) var(--space-3);
		border: 1px solid var(--color-graphite);
		border-radius: 3px;
		background: var(--color-paper);
	}

	input:disabled {
		border-color: var(--color-rule);
		color: var(--color-graphite);
	}

	button {
		justify-self: start;
		padding: var(--space-2) var(--space-4);
		border: 1px solid var(--color-ink);
		border-radius: 3px;
		background: var(--color-ink);
		color: var(--color-paper);
		font-weight: 600;
		cursor: pointer;
	}

	button.secondary {
		background: transparent;
		color: var(--color-ink);
	}

	button:disabled {
		border-color: var(--color-rule);
		background: var(--color-rule);
		color: var(--color-graphite);
		cursor: not-allowed;
	}

	.run_report {
		display: grid;
		gap: var(--space-4);
		padding-top: var(--space-4);
		border-top: 1px solid var(--color-rule);
	}

	.problem {
		padding: var(--space-2) var(--space-3);
		border-left: 3px solid var(--color-alarm);
		background: var(--color-paper);
		color: var(--color-alarm);
		overflow-wrap: anywhere;
	}

	.connection_status {
		color: var(--color-alarm);
		font-size: var(--size-small);
	}

	.connection_status.is_open {
		color: var(--color-graphite);
	}

	.sheet {
		min-height: 60vh;
		padding: var(--space-8) var(--space-6);
		background: var(--color-paper);
		box-shadow:
			0 1px 0 var(--color-rule),
			0 18px 40px -28px rgb(23 33 43 / 0.45);
	}

	.empty_sheet {
		max-width: 34ch;
		color: var(--color-graphite);
		font-family: var(--font-text);
		font-size: var(--size-heading);
		line-height: 1.35;
	}

	/* Put the controls beside the sheet and keep them in view on wide screens */
	@media (min-width: 56rem) {
		.desk {
			grid-template-columns: 19rem minmax(0, 54rem);
			justify-content: center;
			padding: var(--space-12) var(--space-8);
		}

		.controls {
			position: sticky;
			top: var(--space-12);
			align-self: start;
		}

		.sheet {
			padding: var(--space-12);
		}
	}
</style>
