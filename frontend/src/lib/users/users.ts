/* Deletes the user the backend acts for, over its HTTP routes. */

import { request_backend } from '#lib/backend/backend_request.ts';

// Delete the user with every thread, run, checkpoint and file the backend keeps for them
export async function delete_user(): Promise<void> {
	await request_backend('/users/me', { method: 'DELETE' });
}
