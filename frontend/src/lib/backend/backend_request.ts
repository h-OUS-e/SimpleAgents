/* Calls the HTTP routes of the backend, and tells a refusal apart from a failure to answer. */

import { backend_url } from '#lib/config.ts';

// Reports a request the backend refused, or one it never answered
export class BackendRequestError extends Error {
	// Holds the HTTP status of the answer, or null when no answer arrived
	readonly status: number | null;

	constructor(reason: string, status: number | null) {
		super(reason);
		this.status = status;
	}

	// Return whether the backend refused the request itself, so sending it again cannot help
	get is_refusal(): boolean {
		return this.status !== null && this.status >= 400 && this.status < 500;
	}
}

export type BackendRequestOptions = {
	method?: 'GET' | 'PUT' | 'DELETE';
	body?: Blob;
	content_type?: string;
};

// Returns the access token of the signed-in person, or null when nobody is signed in
let read_access_token: () => string | null = () => null;

// Send the access token this reader returns with every request to the backend
export function use_access_token_reader(access_token_reader: () => string | null): void {
	read_access_token = access_token_reader;
}

// Call an HTTP route of the backend and fail with the reason the backend gives
export async function request_backend(
	path: string,
	options: BackendRequestOptions = {}
): Promise<Response> {
	const headers = new Headers();
	if (options.content_type) headers.set('Content-Type', options.content_type);

	const access_token = read_access_token();
	if (access_token) headers.set('Authorization', `Bearer ${access_token}`);

	let response: Response;
	try {
		response = await fetch(`${backend_url}${path}`, {
			method: options.method ?? 'GET',
			body: options.body,
			headers
		});
	} catch {
		throw new BackendRequestError('the server did not answer', null);
	}
	if (response.ok) return response;

	const error_body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
	const reason =
		typeof error_body?.detail === 'string' ? error_body.detail : `status ${response.status}`;
	throw new BackendRequestError(reason, response.status);
}
