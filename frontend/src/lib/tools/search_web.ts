/* Describes what the search_web tool returns for the frontend. */

// Names the tool, matching the backend
export const search_web_tool_name = 'search_web';

export type SearchWebHit = {
	title: string;
	url: string;
};

// Return the hits held in the tool artifact of a search_web tool call
export function read_search_web_hits(
	tool_artifact: Record<string, unknown> | null
): SearchWebHit[] {
	return (tool_artifact?.hits as SearchWebHit[] | undefined) ?? [];
}

// Return whether a hit URL is a web address, so nothing else is ever put in a link
export function is_web_url(url: string): boolean {
	return /^https?:\/\//i.test(url);
}
