<script lang="ts">
	import type { Snippet } from 'svelte';

	type Props = {
		// Holds the address the image loads from, or null while its file link is being fetched
		image_url: string | null;
		file_name: string | null;
		// Adds a short fact after the file name, such as how similar the image is to another
		detail?: string | null;
		// Covers the image with a short notice, such as an upload in progress or why it failed
		notice?: string | null;
		is_failed?: boolean;
		// Shows the buttons that act on the file
		actions?: Snippet;
	};

	let {
		image_url,
		file_name,
		detail = null,
		notice = null,
		is_failed = false,
		actions
	}: Props = $props();

	const shown_file_name = $derived(file_name ?? 'Untitled image');
</script>

<!-- Show one image with its name, a notice over it while it is not saved, and its actions -->
<figure class="file_tile" class:is_failed>
	<div class="image_frame">
		{#if image_url}
			<img src={image_url} alt={shown_file_name} loading="lazy" />
		{/if}
		{#if notice}
			<p class="notice" role="status">{notice}</p>
		{/if}
	</div>

	<figcaption>
		<span class="file_name" title={shown_file_name}>{shown_file_name}</span>
		{#if detail}
			<span class="detail">{detail}</span>
		{/if}
		{#if actions}
			<span class="actions">{@render actions()}</span>
		{/if}
	</figcaption>
</figure>

<style>
	/* Fix the one column to the width of the tile, so a long file name cannot widen the image */
	.file_tile {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: var(--space-2);
		margin: 0;
	}

	.image_frame {
		position: relative;
		aspect-ratio: 1;
		overflow: hidden;
		border: 1px solid var(--color-rule);
		border-radius: 3px;
		background: var(--color-desk);
	}

	.file_tile.is_failed .image_frame {
		border-color: var(--color-alarm);
	}

	img {
		display: block;
		width: 100%;
		height: 100%;
		object-fit: cover;
	}

	.notice {
		position: absolute;
		inset: 0;
		display: grid;
		place-items: center;
		padding: var(--space-3);
		background: rgb(250 251 248 / 0.86);
		font-size: var(--size-small);
		font-weight: 600;
		text-align: center;
		overflow-wrap: anywhere;
	}

	.file_tile.is_failed .notice {
		color: var(--color-alarm);
	}

	figcaption {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: var(--space-2);
		font-size: var(--size-small);
	}

	.file_name {
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.detail {
		flex-shrink: 0;
		color: var(--color-graphite);
	}

	.actions {
		display: flex;
		flex-shrink: 0;
		gap: var(--space-2);
	}

	.actions :global(button) {
		padding: 0;
		border: none;
		background: transparent;
		color: var(--color-graphite);
		cursor: pointer;
	}

	.actions :global(button:hover) {
		color: var(--color-ink);
	}
</style>
