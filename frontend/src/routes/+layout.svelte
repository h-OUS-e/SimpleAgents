<script lang="ts">
	import '@fontsource-variable/literata';
	import '@fontsource-variable/hanken-grotesk';
	import '../app.css';

	import { onMount } from 'svelte';

	import { page } from '$app/state';

	import favicon from '#lib/assets/favicon.svg';
	import SignInForm from '#lib/components/SignInForm.svelte';
	import { sign_in } from '#lib/sign_in/sign_in.svelte.ts';
	import type { LayoutProps } from './$types';

	let { children }: LayoutProps = $props();

	// Lists the pages of the app in the order the navigation shows them
	const pages = [
		{ path: '/', label: 'Article writer' },
		{ path: '/images', label: 'Images' }
	];

	// Show the pages once the person may use them: signed in, or on a backend without sign-in
	const can_use_pages = $derived(sign_in.status === 'signed_in' || sign_in.status === 'off');

	onMount(() => {
		void sign_in.load();
	});
</script>

<svelte:head>
	<link rel="icon" href={favicon} />
</svelte:head>

{#if can_use_pages}
	<div class="page_bar">
		<!-- Link to every page, marking the one that is open -->
		<nav class="page_navigation" aria-label="Pages">
			{#each pages as { path, label } (path)}
				<a href={path} aria-current={page.url.pathname === path ? 'page' : undefined}>{label}</a>
			{/each}
		</nav>

		<!-- Show who is signed in, and let them sign out -->
		{#if sign_in.status === 'signed_in'}
			<p class="signed_in_user">
				<span>{sign_in.user_email}</span>
				<button type="button" onclick={() => sign_in.sign_out()}>Sign out</button>
			</p>
		{/if}
	</div>

	<!-- Build the page again for each user, so nothing of the user before stays on it -->
	{#key sign_in.user_email}
		{@render children()}
	{/key}
{:else if sign_in.status === 'signed_out'}
	<SignInForm {sign_in} />
{:else if sign_in.status === 'unreachable'}
	<p class="app_notice problem">The server could not be reached: {sign_in.problem}</p>
{:else}
	<p class="app_notice">Connecting to the server</p>
{/if}

<style>
	.page_bar {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: var(--space-6);
		padding: var(--space-3) var(--space-4);
		border-bottom: 1px solid var(--color-rule);
		font-size: var(--size-small);
	}

	.page_navigation {
		display: flex;
		gap: var(--space-6);
	}

	a,
	.signed_in_user {
		color: var(--color-graphite);
	}

	a {
		text-decoration: none;
	}

	a:hover,
	a[aria-current='page'] {
		color: var(--color-ink);
	}

	a[aria-current='page'] {
		font-weight: 600;
	}

	.signed_in_user {
		display: flex;
		gap: var(--space-3);
	}

	.signed_in_user button {
		padding: 0;
		border: none;
		background: transparent;
		color: var(--color-graphite);
		cursor: pointer;
	}

	.signed_in_user button:hover {
		color: var(--color-ink);
	}

	.app_notice {
		padding: var(--space-12) var(--space-4);
		color: var(--color-graphite);
		text-align: center;
	}

	.app_notice.problem {
		color: var(--color-alarm);
	}

	@media (min-width: 56rem) {
		.page_bar {
			padding: var(--space-3) var(--space-8);
		}
	}
</style>
