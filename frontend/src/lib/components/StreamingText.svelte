<script lang="ts">
	type Props = {
		text: string;
		is_open: boolean;
	};

	let { text, is_open }: Props = $props();
</script>

<!-- Show the text, followed by a caret while more of it is still arriving -->
<!-- prettier-ignore -->
<span class="streaming_text">{text}</span>{#if is_open}<span class="caret" aria-hidden="true"
	></span>{/if}

<style>
	.streaming_text {
		white-space: pre-wrap;
	}

	.caret {
		display: inline-block;
		width: 0.45em;
		height: 1em;
		margin-left: 0.08em;
		background: var(--color-highlighter);
		vertical-align: -0.12em;
		animation: caret_blink 1s steps(2, start) infinite;
	}

	@keyframes caret_blink {
		to {
			visibility: hidden;
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.caret {
			animation: none;
		}
	}
</style>
