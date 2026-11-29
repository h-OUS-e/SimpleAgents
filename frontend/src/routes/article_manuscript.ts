/* Builds what the manuscript shows, from a run in progress or from a saved run. */

import type { SavedRun } from '#lib/run_history/run_history.ts';
import type { FieldPath } from '#lib/run_state/field_tree.ts';
import type { RunState } from '#lib/run_state/run_state.svelte.ts';

import { planner_node_name, writer_node_name, type ArticleOutline } from './article_outline';

export type ManuscriptSection = {
	// Holds the text of the section, or undefined before its writer has started
	section_text: string | undefined;
	is_being_written: boolean;
};

export type Manuscript = {
	outline: ArticleOutline;
	// Holds one entry per section of the outline, in outline order
	sections: ManuscriptSection[];
	// Returns whether the planner is still writing the outline field at this path
	is_field_open: (field_path: FieldPath) => boolean;
};

// Build the manuscript of a run from the tasks it has started so far
export function build_run_manuscript(run_state: RunState): Manuscript {
	const planner_task = run_state.tasks_of_node(planner_node_name).at(0);
	const writer_tasks = run_state.tasks_of_node(writer_node_name);
	const outline = (planner_task?.structured_output ?? {}) as ArticleOutline;

	// Pair each section with the writer task that was sent its position
	const sections = (outline.sections ?? []).map((_, section_index) => {
		const writer_task = writer_tasks.find(
			(task) => task.task_input?.section_index === section_index
		);
		return {
			section_text: writer_task?.message_text,
			is_being_written: writer_task !== undefined && !writer_task.is_finished
		};
	});

	return {
		outline,
		sections,
		is_field_open: (field_path) => planner_task?.is_field_open(field_path) ?? false
	};
}

// Build the manuscript of a saved run from its graph output, or return null when it has none
export function build_saved_manuscript(saved_run: SavedRun): Manuscript | null {
	const outline = saved_run.graph_output?.outline as ArticleOutline | null | undefined;
	if (!outline) return null;

	const section_texts = (saved_run.graph_output?.section_texts ?? []) as string[];
	return {
		outline,
		sections: (outline.sections ?? []).map((_, section_index) => ({
			section_text: section_texts[section_index],
			is_being_written: false
		})),
		is_field_open: () => false
	};
}
