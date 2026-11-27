/* Describes the planner's structured output while it may still be incomplete. */

export type ArticleSection = {
	heading?: string;
	key_points?: string[];
};

export type ArticleOutline = {
	title?: string;
	sections?: ArticleSection[];
};

// Names the nodes of the article graph, matching the backend
export const planner_node_name = 'planner';
export const writer_node_name = 'writer';
