<script lang="ts">
	import StreamingText from '#lib/components/StreamingText.svelte';

	import type { Manuscript } from './article_manuscript';

	type Props = {
		manuscript: Manuscript;
	};

	let { manuscript }: Props = $props();

	const outline = $derived(manuscript.outline);
</script>

<article class="manuscript">
	<!-- Show the title as the planner writes it -->
	{#if outline.title !== undefined}
		<h1>
			<StreamingText text={outline.title} is_open={manuscript.is_field_open(['title'])} />
		</h1>
	{/if}

	<!-- Show each section: its heading, the planner's key points beside it, and the writer's text -->
	{#each outline.sections ?? [] as section, section_index (section_index)}
		{@const manuscript_section = manuscript.sections[section_index]}
		<section class:is_being_written={manuscript_section?.is_being_written ?? false}>
			<h2>
				<StreamingText
					text={section.heading ?? ''}
					is_open={manuscript.is_field_open(['sections', section_index, 'heading'])}
				/>
			</h2>

			<ul class="key_points" aria-label="Key points for this section">
				{#each section.key_points ?? [] as key_point, key_point_index (key_point_index)}
					<li>
						<StreamingText
							text={key_point}
							is_open={manuscript.is_field_open([
								'sections',
								section_index,
								'key_points',
								key_point_index
							])}
						/>
					</li>
				{/each}
			</ul>

			{#if manuscript_section?.section_text !== undefined}
				<p class="section_text">
					<StreamingText
						text={manuscript_section.section_text}
						is_open={manuscript_section.is_being_written}
					/>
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
