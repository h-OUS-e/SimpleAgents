<script lang="ts">
	import { is_web_url, read_search_web_hits } from '#lib/tools/search_web.ts';

	type Props = {
		tool_artifact: Record<string, unknown> | null;
	};

	let { tool_artifact }: Props = $props();

	const hits = $derived(read_search_web_hits(tool_artifact));
</script>

<!-- List the title of every hit as a link to its page -->
{#if hits.length > 0}
	<ul class="search_web_hits">
		{#each hits as hit, hit_index (hit_index)}
			<li>
				{#if is_web_url(hit.url)}
					<a href={hit.url} target="_blank" rel="noopener noreferrer">{hit.title}</a>
				{:else}
					{hit.title}
				{/if}
			</li>
		{/each}
	</ul>
{:else}
	<p class="no_hits">No hits</p>
{/if}

<style>
	.search_web_hits {
		display: grid;
		gap: var(--space-1);
		padding: 0;
		list-style: none;
	}

	li {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	a {
		color: var(--color-cobalt);
		text-decoration-thickness: 1px;
		text-underline-offset: 2px;
	}

	.no_hits {
		color: var(--color-graphite);
	}
</style>
