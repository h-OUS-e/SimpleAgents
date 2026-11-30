<script lang="ts">
	import { onMount } from 'svelte';
	import { SvelteMap, SvelteSet } from 'svelte/reactivity';

	import { BackendRequestError } from '#lib/backend/backend_request.ts';
	import FileTile from '#lib/components/FileTile.svelte';
	import {
		create_file_link,
		delete_file,
		list_files,
		search_similar_files,
		type SavedFile,
		type SimilarFile
	} from '#lib/file_library/file_library.ts';
	import { FileUploads, type FileUpload } from '#lib/file_library/file_uploads.svelte.ts';

	// Lists the image types the file input offers, which the backend accepts as uploads
	const image_content_types = 'image/png,image/jpeg,image/webp,image/gif,image/svg+xml';

	const file_uploads = new FileUploads();
	const file_links = new SvelteMap<string, string>();

	// Holds the files being deleted, so a second click on Delete asks the backend only once
	const deleting_file_ids = new SvelteSet<string>();

	let saved_files = $state<SavedFile[]>([]);
	let file_library_error_message = $state<string | null>(null);

	// Hold the image the person chose to compare, and the saved images most similar to it
	let compared_file = $state<{ file_id: string; file_name: string | null } | null>(null);
	let similar_files = $state<SimilarFile[]>([]);
	let is_comparing = $state(false);
	let comparison_problem = $state<string | null>(null);

	// Leave out the saved images this page uploaded itself, since their uploads already show them
	const other_saved_images = $derived(
		saved_files.filter(
			(saved_file) =>
				saved_file.content_type.startsWith('image/') &&
				!file_uploads.uploads.some((upload) => upload.file_id === saved_file.file_id)
		)
	);
	const has_images = $derived(file_uploads.uploads.length > 0 || other_saved_images.length > 0);

	onMount(() => {
		void load_files();
		return () => file_uploads.destroy();
	});

	// Read the saved files from the backend, then exchange each file id for a file link
	async function load_files(): Promise<void> {
		try {
			saved_files = await list_files();
			file_library_error_message = null;
		} catch (error) {
			file_library_error_message = (error as Error).message;
			return;
		}
		await Promise.all(saved_files.map((saved_file) => load_file_link(saved_file.file_id)));
	}

	// Exchange a file id for a file link, leaving the image empty when the backend gives none
	async function load_file_link(file_id: string): Promise<void> {
		try {
			file_links.set(file_id, (await create_file_link(file_id)).file_link);
		} catch {
			file_links.delete(file_id);
		}
	}

	// Return where an image loads from, which is the browser's own copy when this page uploaded it
	function find_image_url(file_id: string): string | null {
		const upload = file_uploads.uploads.find((other_upload) => other_upload.file_id === file_id);
		return upload?.local_url ?? file_links.get(file_id) ?? null;
	}

	// Find the saved images most similar to one, and show them above the other images
	async function compare_file(file_id: string, file_name: string | null): Promise<void> {
		compared_file = { file_id, file_name };
		similar_files = [];
		comparison_problem = null;
		is_comparing = true;

		try {
			similar_files = await search_similar_files(file_id);
		} catch (error) {
			// Explain the one refusal the person can do something about, which is a missing embedding
			const has_no_embedding = error instanceof BackendRequestError && error.status === 409;
			comparison_problem = has_no_embedding
				? 'This image cannot be compared yet. Only PNG and JPEG images are compared, and a new image takes a moment.'
				: `Similar images could not be found: ${(error as Error).message}`;
		} finally {
			is_comparing = false;
		}
	}

	// Stop showing the images similar to the one that was compared
	function close_comparison(): void {
		compared_file = null;
		similar_files = [];
		comparison_problem = null;
	}

	// Return how similar an image is as a share of a hundred, the way the page shows it
	function describe_similarity(similarity: number): string {
		return `${Math.round(similarity * 100)}% similar`;
	}

	// Start uploading every file the person chose, and show each one at once
	function choose_files(change_event: Event): void {
		const file_input = change_event.currentTarget as HTMLInputElement;
		for (const file of file_input.files ?? []) file_uploads.add(file);
		file_input.value = '';
	}

	// Return the notice that covers an upload until the backend has saved it
	function describe_upload(upload: FileUpload): string | null {
		if (upload.status === 'uploading') return 'Uploading';
		if (upload.status === 'failed') return `Upload failed: ${upload.error_message}`;
		return null;
	}

	// Ask before deleting an image, since it cannot be brought back
	function confirm_deletion(file_name: string | null): boolean {
		return confirm(`Delete "${file_name ?? 'Untitled image'}"? It cannot be brought back.`);
	}

	// Stop showing an upload, deleting its file from the backend when it was already saved
	async function remove_upload(upload: FileUpload): Promise<void> {
		if (upload.status === 'saved') {
			if (!confirm_deletion(upload.file.name)) return;
			if (!(await delete_saved_file(upload.file_id))) return;
		}
		file_uploads.remove(upload);
	}

	// Delete a saved image once the person confirms
	async function remove_saved_file(saved_file: SavedFile): Promise<void> {
		if (!confirm_deletion(saved_file.file_name)) return;
		await delete_saved_file(saved_file.file_id);
	}

	// Delete a file from the backend and the page, and return whether the backend deleted it
	async function delete_saved_file(file_id: string): Promise<boolean> {
		if (deleting_file_ids.has(file_id)) return false;
		deleting_file_ids.add(file_id);

		try {
			await delete_file(file_id);
		} catch (error) {
			file_library_error_message = (error as Error).message;
			return false;
		} finally {
			deleting_file_ids.delete(file_id);
		}
		saved_files = saved_files.filter((saved_file) => saved_file.file_id !== file_id);
		file_links.delete(file_id);

		// Drop the deleted image from the comparison, or close a comparison that was about it
		if (compared_file?.file_id === file_id) close_comparison();
		similar_files = similar_files.filter(
			(similar_file) => similar_file.saved_file.file_id !== file_id
		);
		file_library_error_message = null;
		return true;
	}
</script>

<svelte:head>
	<title>Images</title>
</svelte:head>

<div class="library">
	<header>
		<h1>Images</h1>
		<p class="summary">
			Each image shows as soon as you choose it and uploads in the background. Only you can load
			your images. Choose Similar on an image to find the ones that look most like it.
		</p>
	</header>

	<!-- Let the person choose images to upload -->
	<label class="upload_control">
		<span class="upload_button">Upload images</span>
		<input type="file" accept={image_content_types} multiple onchange={choose_files} />
	</label>

	{#if file_library_error_message}
		<p class="problem">The images could not be reached: {file_library_error_message}</p>
	{/if}

	<!-- Show the saved images most similar to the one the person chose to compare -->
	{#if compared_file}
		<section class="comparison" aria-live="polite">
			<div class="comparison_heading">
				<h2>Similar to {compared_file.file_name ?? 'Untitled image'}</h2>
				<button type="button" class="text_button" onclick={close_comparison}>Close</button>
			</div>

			{#if comparison_problem}
				<p class="problem">{comparison_problem}</p>
			{:else if is_comparing}
				<p class="empty_library">Looking for similar images</p>
			{:else if similar_files.length > 0}
				<ul class="image_grid">
					{#each similar_files as similar_file (similar_file.saved_file.file_id)}
						<li>
							<FileTile
								image_url={find_image_url(similar_file.saved_file.file_id)}
								file_name={similar_file.saved_file.file_name}
								detail={describe_similarity(similar_file.similarity)}
							/>
						</li>
					{/each}
				</ul>
			{:else}
				<p class="empty_library">No other image can be compared with this one yet.</p>
			{/if}
		</section>
	{/if}

	{#if has_images}
		<ul class="image_grid">
			<!-- Show the images chosen on this page first, each from the browser's own copy -->
			{#each file_uploads.uploads as upload (upload.file_id)}
				<li>
					<FileTile
						image_url={upload.local_url}
						file_name={upload.file.name}
						notice={describe_upload(upload)}
						is_failed={upload.status === 'failed'}
					>
						{#snippet actions()}
							{#if upload.status === 'failed' && upload.can_retry}
								<button type="button" onclick={() => file_uploads.retry(upload)}>Retry</button>
							{/if}
							{#if upload.status === 'saved'}
								<button
									type="button"
									onclick={() => compare_file(upload.file_id, upload.file.name)}
								>
									Similar
								</button>
							{/if}
							{#if upload.status !== 'uploading'}
								<button type="button" onclick={() => remove_upload(upload)}>
									{upload.status === 'saved' ? 'Delete' : 'Remove'}
								</button>
							{/if}
						{/snippet}
					</FileTile>
				</li>
			{/each}

			<!-- Show every other saved image through its file link -->
			{#each other_saved_images as saved_file (saved_file.file_id)}
				<li>
					<FileTile
						image_url={file_links.get(saved_file.file_id) ?? null}
						file_name={saved_file.file_name}
					>
						{#snippet actions()}
							<button
								type="button"
								onclick={() => compare_file(saved_file.file_id, saved_file.file_name)}
							>
								Similar
							</button>
							<button type="button" onclick={() => remove_saved_file(saved_file)}>Delete</button>
						{/snippet}
					</FileTile>
				</li>
			{/each}
		</ul>
	{:else if !file_library_error_message}
		<p class="empty_library">Images you upload are kept here.</p>
	{/if}
</div>

<style>
	.library {
		display: grid;
		gap: var(--space-6);
		max-width: 72rem;
		margin: 0 auto;
		padding: var(--space-6) var(--space-4);
	}

	h1 {
		font-size: 1.25rem;
		font-weight: 700;
		letter-spacing: -0.01em;
	}

	.summary,
	.empty_library {
		color: var(--color-graphite);
	}

	.summary {
		max-width: 60ch;
		margin-top: var(--space-1);
	}

	.upload_control {
		justify-self: start;
	}

	/* Hide the file input itself, and let its label act as the button */
	.upload_control input {
		position: absolute;
		width: 1px;
		height: 1px;
		opacity: 0;
	}

	.upload_button {
		display: inline-block;
		padding: var(--space-2) var(--space-4);
		border: 1px solid var(--color-ink);
		border-radius: 3px;
		background: var(--color-ink);
		color: var(--color-paper);
		font-weight: 600;
		cursor: pointer;
	}

	.upload_control:focus-within .upload_button {
		outline: 2px solid var(--color-cobalt);
		outline-offset: 2px;
	}

	.problem {
		padding: var(--space-2) var(--space-3);
		border-left: 3px solid var(--color-alarm);
		background: var(--color-paper);
		color: var(--color-alarm);
		overflow-wrap: anywhere;
	}

	.comparison {
		display: grid;
		gap: var(--space-4);
		padding: var(--space-4);
		border-left: 3px solid var(--color-highlighter);
		background: var(--color-paper);
	}

	.comparison_heading {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: var(--space-3);
	}

	h2 {
		font-size: var(--size-interface);
		font-weight: 700;
	}

	.text_button {
		padding: 0;
		border: none;
		background: transparent;
		color: var(--color-graphite);
		font-size: var(--size-small);
		cursor: pointer;
	}

	.text_button:hover {
		color: var(--color-ink);
	}

	.image_grid {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(11rem, 1fr));
		gap: var(--space-6) var(--space-4);
		padding: 0;
		list-style: none;
	}

	/* Let a tile shrink to its column, so a long file name is cut short and never widens it */
	.image_grid > li {
		min-width: 0;
	}

	@media (min-width: 56rem) {
		.library {
			padding: var(--space-12) var(--space-8);
		}
	}
</style>
