/* Uploads files in the background, while the page shows each one from the browser's own copy. */

import { BackendRequestError } from '#lib/backend/backend_request.ts';
import { upload_file, type SavedFile } from '#lib/file_library/file_library.ts';

export type FileUploadStatus = 'uploading' | 'saved' | 'failed';

// Holds one file the person chose, from the moment it is chosen until the backend has saved it
export class FileUpload {
	readonly file_id: string;
	readonly file: File;

	// Holds an address that shows the browser's own copy of the file, before any upload
	readonly local_url: string;

	status = $state<FileUploadStatus>('uploading');
	saved_file = $state<SavedFile | null>(null);
	error_message = $state<string | null>(null);

	// Tells whether sending the same file again can succeed, which it cannot after a refusal
	can_retry = $state(false);

	constructor(file: File) {
		this.file_id = crypto.randomUUID();
		this.file = file;
		this.local_url = URL.createObjectURL(file);
	}
}

export class FileUploads {
	uploads = $state<FileUpload[]>([]);

	// Return whether any upload is still in progress, so a page can wait before it uses the files
	get is_uploading(): boolean {
		return this.uploads.some((upload) => upload.status === 'uploading');
	}

	// Show a file at once and start uploading it under an id chosen here
	add(file: File): FileUpload {
		this.uploads.unshift(new FileUpload(file));
		const upload = this.uploads[0];
		void this.#upload(upload);
		return upload;
	}

	// Upload a failed file again under the same id, so the backend never saves it twice
	async retry(upload: FileUpload): Promise<void> {
		if (upload.status === 'failed') await this.#upload(upload);
	}

	// Stop showing an upload and release the browser's copy of its file
	remove(upload: FileUpload): void {
		this.uploads = this.uploads.filter((other_upload) => other_upload !== upload);
		URL.revokeObjectURL(upload.local_url);
	}

	// Release the browser's copy of every file, for when the page is left
	destroy(): void {
		for (const upload of this.uploads) URL.revokeObjectURL(upload.local_url);
		this.uploads = [];
	}

	// Upload a file, trying once more by itself when the backend failed to answer
	async #upload(upload: FileUpload): Promise<void> {
		upload.status = 'uploading';
		upload.error_message = null;

		let upload_error = await this.#try_upload(upload);
		if (upload_error && !upload_error.is_refusal) upload_error = await this.#try_upload(upload);
		if (!upload_error) return;

		upload.status = 'failed';
		upload.error_message = upload_error.message;
		upload.can_retry = !upload_error.is_refusal;
	}

	// Send the file once, and return the error instead of raising it when the upload failed
	async #try_upload(upload: FileUpload): Promise<BackendRequestError | null> {
		try {
			upload.saved_file = await upload_file(upload.file_id, upload.file);
			upload.status = 'saved';
			return null;
		} catch (error) {
			if (error instanceof BackendRequestError) return error;
			throw error;
		}
	}
}
