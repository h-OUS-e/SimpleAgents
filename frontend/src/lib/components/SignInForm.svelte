<script lang="ts">
	import type { SignIn } from '#lib/sign_in/sign_in.svelte.ts';

	type Props = {
		sign_in: SignIn;
	};

	let { sign_in }: Props = $props();

	let email = $state('');
	let is_sending = $state(false);

	// Holds the address the sign-in link was sent to, once it has been sent
	let sent_to_email = $state<string | null>(null);

	// Email the sign-in link to the address in the form
	async function send_sign_in_link(submit_event: SubmitEvent): Promise<void> {
		submit_event.preventDefault();
		if (!email.trim() || is_sending) return;

		is_sending = true;
		const was_sent = await sign_in.send_sign_in_link(email.trim());
		is_sending = false;
		sent_to_email = was_sent ? email.trim() : null;
	}
</script>

<!-- Ask for an email address to send a sign-in link to, and offer Google when it is set up -->
<section class="sign_in_form" aria-labelledby="sign_in_heading">
	<h1 id="sign_in_heading">Sign in</h1>
	<p class="summary">
		Enter your email address and open the link we send you. There is no password to remember.
	</p>

	<form onsubmit={send_sign_in_link}>
		<label for="email">Email address</label>
		<input
			id="email"
			type="email"
			bind:value={email}
			placeholder="you@example.com"
			autocomplete="email"
			required
		/>
		<button type="submit" disabled={!email.trim() || is_sending}>
			{is_sending ? 'Sending the link' : 'Email me a sign-in link'}
		</button>
	</form>

	{#if sent_to_email}
		<p class="notice" role="status">
			A sign-in link is on its way to {sent_to_email}. Open it in this browser.
		</p>
	{/if}

	{#if sign_in.is_google_offered}
		<button type="button" class="secondary" onclick={() => sign_in.sign_in_with_google()}>
			Continue with Google
		</button>
	{/if}

	{#if sign_in.problem}
		<p class="problem">Sign-in did not work: {sign_in.problem}</p>
	{/if}
</section>

<style>
	.sign_in_form {
		display: grid;
		gap: var(--space-4);
		max-width: 24rem;
		margin: var(--space-12) auto;
		padding: var(--space-8) var(--space-6);
		background: var(--color-paper);
		box-shadow:
			0 1px 0 var(--color-rule),
			0 18px 40px -28px rgb(23 33 43 / 0.45);
	}

	h1 {
		font-size: 1.25rem;
		font-weight: 700;
		letter-spacing: -0.01em;
	}

	.summary {
		color: var(--color-graphite);
	}

	form {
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

	.notice {
		padding: var(--space-2) var(--space-3);
		border-left: 3px solid var(--color-highlighter);
	}

	.problem {
		padding: var(--space-2) var(--space-3);
		border-left: 3px solid var(--color-alarm);
		color: var(--color-alarm);
		overflow-wrap: anywhere;
	}
</style>
