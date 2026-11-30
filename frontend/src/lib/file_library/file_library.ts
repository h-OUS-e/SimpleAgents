/* Uploads, lists, links and deletes the files the backend keeps, over its HTTP routes. */

import { request_backend } from '#lib/backend/backend_request.ts';

// Describes a saved file, matching `SavedFile` in the backend
export type SavedFile = {
	file_id: string;
	content_type: string;
	byte_size: number;
	file_name: string | null;
	run_id: string | null;
	created_at: string;
	updated_at: string;
};

// Describes a link that loads a file for a short time, matching `FileLink` in the backend
export type FileLink = {
	file_id: string;
	file_link: string;
	link_seconds: number;
};

// Save a file under an id the frontend chose, which a repeated upload may use again
export async function upload_file(file_id: string, file: File): Promise<SavedFile> {
	const response = await request_backend(
		`/files/${file_id}?file_name=${encodeURIComponent(file.name)}`,
		{ method: 'PUT', body: file, content_type: file.type }
	);
	return (await response.json()) as SavedFile;
}

// Return the saved files, the newest first
export async function list_files(): Promise<SavedFile[]> {
	const response = await request_backend('/files');
	return (await response.json()) as SavedFile[];
}

// Exchange the id of a file for a link that loads it without a sign-in token
export async function create_file_link(file_id: string): Promise<FileLink> {
	const response = await request_backend(`/files/${file_id}/link`);
	return (await response.json()) as FileLink;
}

// Delete a saved file together with its bytes
export async function delete_file(file_id: string): Promise<void> {
	await request_backend(`/files/${file_id}`, { method: 'DELETE' });
}

// Describes a file similar to another, matching `SimilarFile` in the backend
export type SimilarFile = {
	saved_file: SavedFile;
	// Holds how alike the two files are, where 1 means their embeddings point the same way
	similarity: number;
};

// Return the saved files most similar to one, the most similar first
export async function search_similar_files(file_id: string): Promise<SimilarFile[]> {
	const response = await request_backend(`/files/${file_id}/similar`);
	return (await response.json()) as SimilarFile[];
}
