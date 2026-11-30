/* Holds the one WebSocket connection of the page and reopens it when it drops. */

import {
	first_reconnect_delay_milliseconds,
	longest_reconnect_delay_milliseconds
} from '#lib/config.ts';
import type { ClientEvent, ServerEvent } from '#lib/events/events.ts';

export type ConnectionStatus = 'connecting' | 'open' | 'reconnecting' | 'closed';

type ServerEventListener = (server_event: ServerEvent) => void;
type OpenListener = () => void;

// Describes where a connection reads the access token of the signed-in person
export type AccessTokenSource = {
	access_token: string | null;
	on_access_token_change: (listener: () => void) => () => void;
};

export class Connection {
	status = $state<ConnectionStatus>('closed');

	#connection_url: string;
	#web_socket: WebSocket | null = null;
	#server_event_listeners = new Set<ServerEventListener>();
	#open_listeners = new Set<OpenListener>();
	#unsent_client_events: ClientEvent[] = [];
	#failed_attempt_count = 0;
	#reconnect_timer: ReturnType<typeof setTimeout> | null = null;
	#is_closed_by_page = true;
	#access_token_source: AccessTokenSource | null;
	#stop_following_access_token: (() => void) | null = null;

	constructor(connection_url: string, access_token_source: AccessTokenSource | null = null) {
		this.#connection_url = connection_url;
		this.#access_token_source = access_token_source;
	}

	// Open the connection and keep it open until `close` is called
	open(): void {
		this.#is_closed_by_page = false;
		this.status = 'connecting';

		// Tell the backend each renewed access token, since it refuses an expired one
		this.#stop_following_access_token =
			this.#access_token_source?.on_access_token_change(() => this.#authenticate()) ?? null;
		this.#open_web_socket();
	}

	// Close the connection for good, without reconnecting
	close(): void {
		this.#is_closed_by_page = true;
		this.#stop_following_access_token?.();
		if (this.#reconnect_timer !== null) clearTimeout(this.#reconnect_timer);
		this.#web_socket?.close();
		this.status = 'closed';
	}

	// Send a client event now, or as soon as the connection is open again
	send(client_event: ClientEvent): void {
		if (this.#web_socket?.readyState === WebSocket.OPEN) {
			this.#web_socket.send(JSON.stringify(client_event));
		} else {
			this.#unsent_client_events.push(client_event);
		}
	}

	// Call the listener for every server event, and return a function that stops it
	on_server_event(listener: ServerEventListener): () => void {
		this.#server_event_listeners.add(listener);
		return () => this.#server_event_listeners.delete(listener);
	}

	// Call the listener each time the connection opens, after unsent client events go out
	on_open(listener: OpenListener): () => void {
		this.#open_listeners.add(listener);
		return () => this.#open_listeners.delete(listener);
	}

	// Name the signed-in person to the backend, when the connection is open and has a token
	#authenticate(): void {
		const access_token = this.#access_token_source?.access_token;
		if (!access_token || this.#web_socket?.readyState !== WebSocket.OPEN) return;
		this.#web_socket.send(
			JSON.stringify({
				type: 'connection-authenticate',
				data: { access_token }
			} satisfies ClientEvent)
		);
	}

	// Create the WebSocket and wire its lifecycle to this connection
	#open_web_socket(): void {
		const web_socket = new WebSocket(this.#connection_url);
		this.#web_socket = web_socket;

		web_socket.addEventListener('open', () => {
			this.#failed_attempt_count = 0;
			this.status = 'open';

			// Authenticate before anything else, since the backend acts on no event before that
			this.#authenticate();

			// Send what was queued while closed first, so a queued run exists before its replay
			for (const client_event of this.#unsent_client_events.splice(0)) this.send(client_event);
			for (const open_listener of this.#open_listeners) open_listener();
		});

		web_socket.addEventListener('message', (message_event) => {
			const server_event = JSON.parse(message_event.data) as ServerEvent;
			for (const listener of this.#server_event_listeners) listener(server_event);
		});

		web_socket.addEventListener('close', () => {
			if (this.#is_closed_by_page) return;
			this.status = 'reconnecting';
			this.#schedule_reconnect();
		});
	}

	// Wait longer after each failed attempt, up to the longest delay, then try again
	#schedule_reconnect(): void {
		const reconnect_delay_milliseconds = Math.min(
			first_reconnect_delay_milliseconds * 2 ** this.#failed_attempt_count,
			longest_reconnect_delay_milliseconds
		);
		this.#failed_attempt_count += 1;
		this.#reconnect_timer = setTimeout(() => this.#open_web_socket(), reconnect_delay_milliseconds);
	}
}
