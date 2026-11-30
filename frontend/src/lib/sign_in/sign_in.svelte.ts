/* Signs the person in through Supabase Auth when the backend requires it, and holds the access token. */

import { createClient, type Session, type SupabaseClient } from '@supabase/supabase-js';

import { request_backend, use_access_token_reader } from '#lib/backend/backend_request.ts';

export type SignInStatus =
	// The backend has not yet said whether it requires sign-in
	| 'loading'
	// The backend could not be asked
	| 'unreachable'
	// The backend requires no sign-in, so every request acts for its local user
	| 'off'
	| 'signed_out'
	| 'signed_in';

// Describes what the backend answers on `/sign-in`, matching `SignInSettings` in the backend
type SignInSettings = {
	is_sign_in_required: boolean;
	supabase_url: string | null;
	supabase_publishable_key: string | null;
};

type AccessTokenListener = () => void;

export class SignIn {
	status = $state<SignInStatus>('loading');
	user_email = $state<string | null>(null);
	access_token = $state<string | null>(null);

	// Tells whether the sign-in service offers Google, which it does once its credentials are set
	is_google_offered = $state(false);
	problem = $state<string | null>(null);

	#supabase_client: SupabaseClient | null = null;
	#access_token_listeners = new Set<AccessTokenListener>();

	// Ask the backend whether it requires sign-in, and pick up a session the browser already has
	async load(): Promise<void> {
		// Send the access token with every request to the backend from here on
		use_access_token_reader(() => this.access_token);

		let sign_in_settings: SignInSettings;
		try {
			sign_in_settings = (await (await request_backend('/sign-in')).json()) as SignInSettings;
		} catch (error) {
			this.status = 'unreachable';
			this.problem = (error as Error).message;
			return;
		}

		const { supabase_url, supabase_publishable_key } = sign_in_settings;
		if (!sign_in_settings.is_sign_in_required || !supabase_url || !supabase_publishable_key) {
			this.status = 'off';
			return;
		}

		// Follow every change of the session, including the one a sign-in link in the address makes
		this.#supabase_client = createClient(supabase_url, supabase_publishable_key);
		this.#supabase_client.auth.onAuthStateChange((_event, session) => this.#apply_session(session));
		this.#apply_session((await this.#supabase_client.auth.getSession()).data.session);
		void this.#load_offered_methods(supabase_url, supabase_publishable_key);
	}

	// Call the listener each time the access token changes, and return a function that stops it
	on_access_token_change(listener: AccessTokenListener): () => void {
		this.#access_token_listeners.add(listener);
		return () => this.#access_token_listeners.delete(listener);
	}

	// Email the person a link that signs them in when they open it
	async send_sign_in_link(email: string): Promise<boolean> {
		return this.#attempt(() =>
			this.#supabase_client!.auth.signInWithOtp({
				email,
				options: { emailRedirectTo: window.location.origin }
			})
		);
	}

	// Send the person to Google, which sends them back signed in
	async sign_in_with_google(): Promise<boolean> {
		return this.#attempt(() =>
			this.#supabase_client!.auth.signInWithOAuth({
				provider: 'google',
				options: { redirectTo: window.location.origin }
			})
		);
	}

	async sign_out(): Promise<boolean> {
		return this.#attempt(() => this.#supabase_client!.auth.signOut());
	}

	// Call the sign-in service, keep the reason when it refuses, and return whether it accepted
	async #attempt(call: () => Promise<{ error: { message: string } | null }>): Promise<boolean> {
		this.problem = null;
		const { error } = await call();
		if (error) this.problem = error.message;
		return error === null;
	}

	// Hold what a session says about the person, and tell the listeners when the token changed
	#apply_session(session: Session | null): void {
		const access_token = session?.access_token ?? null;
		const has_token_changed = access_token !== this.access_token;

		this.access_token = access_token;
		this.user_email = session?.user.email ?? null;
		this.status = session ? 'signed_in' : 'signed_out';

		if (has_token_changed) {
			for (const listener of this.#access_token_listeners) listener();
		}
	}

	// Ask the sign-in service whether it offers Google, and offer none when it cannot be asked
	async #load_offered_methods(supabase_url: string, supabase_publishable_key: string) {
		try {
			const response = await fetch(`${supabase_url}/auth/v1/settings`, {
				headers: { apikey: supabase_publishable_key }
			});
			const auth_settings = (await response.json()) as { external?: { google?: boolean } };
			this.is_google_offered = auth_settings.external?.google === true;
		} catch {
			this.is_google_offered = false;
		}
	}
}

// Holds the sign-in of the whole app, since the person signs in once for every page
export const sign_in = new SignIn();
