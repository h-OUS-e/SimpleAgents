<script lang="ts">
	import StreamingText from '#lib/components/StreamingText.svelte';
	import type { RunState, TaskState } from '#lib/run_state/run_state.svelte.ts';

	import { planner_node_name, writer_node_name, type ArticleOutline } from './article_outline';

	type Props = {
		run_state: RunState;
	};

	let { run_state }: Props = $props();

	const planner_task = $derived(run_state.tasks_of_node(planner_node_name).at(0));
	const outline = $derived((planner_task?.structured_output ?? {}) as ArticleOutline);

	// Return the writer task that was sent the section at this position
	function find_writer_task(section_index: number): TaskState | undefined {
		return run_state
			.tasks_of_node(writer_node_name)
			.find((task) => task.task_input?.section_index === section_index);
	}
</script>

<article class="manuscript">
	<!-- Show the title as the planner writes it -->
	{#if outline.title !== undefined}
		<h1>
			<StreamingText
				text={outline.title}
				is_open={planner_task?.is_field_open(['title']) ?? false}
			/>
		</h1>
	{/if}

	<!-- Show each section: its heading, the planner's key points beside it, and the writer's text -->
	{#each outline.sections ?? [] as section, section_index (section_index)}
		{@const writer_task = find_writer_task(section_index)}
		<section class:is_being_written={writer_task !== undefined && !writer_task.is_finished}>
			<h2>
				<StreamingText
					text={section.heading ?? ''}
					is_open={planner_task?.is_field_open(['sections', section_index, 'heading']) ?? false}
				/>
			</h2>

			<ul class="key_points" aria-label="Key points for this section">
				{#each section.key_points ?? [] as key_point, key_point_index (key_point_index)}
					<li>
						<StreamingText
							text={key_point}
							is_open={planner_task?.is_field_open([
								'sections',
								section_index,
								'key_points',
								key_point_index
							]) ?? false}
						/>
					</li>
				{/each}
			</ul>

			{#if writer_task}
				<p class="section_text">
					<StreamingText text={writer_task.message_text} is_open={!writer_task.is_finished} />
				</p>
			{/if}
		</section>
	{/each}
</article>

<style>
	.manuscript {
		font-family: var(--font-text);
		font-size: var(--size-text);
		line-height: 1.7;
	}

	h1 {
		max-width: 20ch;
		margin-bottom: var(--space-12);
		font-size: var(--size-title);
		font-weight: 650;
		line-height: 1.1;
		letter-spacing: -0.015em;
	}

	section {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: var(--space-2) var(--space-8);
		padding-left: var(--space-4);
		border-left: 3px solid transparent;
	}

	section + section {
		margin-top: var(--space-8);
	}

	section.is_being_written {
		border-left-color: var(--color-highlighter);
	}

	h2 {
		font-size: var(--size-heading);
		font-weight: 600;
		line-height: 1.25;
	}

	.key_points {
		display: grid;
		align-content: start;
		gap: var(--space-1);
		padding: 0;
		color: var(--color-graphite);
		font-family: var(--font-interface);
		font-size: var(--size-small);
		line-height: 1.4;
		list-style: none;
	}

	.section_text {
		max-width: 62ch;
	}

	/* Move the key points into the margin beside the text on wide screens */
	@media (min-width: 72rem) {
		section {
			grid-template-columns: minmax(0, 1fr) 11rem;
		}

		h2,
		.section_text {
			grid-column: 1;
		}

		.key_points {
			grid-column: 2;
			grid-row: 1 / span 2;
			padding-top: 0.55rem;
			padding-left: var(--space-3);
			border-left: 1px solid var(--color-rule);
		}
	}
</style>
