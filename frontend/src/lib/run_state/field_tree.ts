/* Rebuilds a structured output from field events while it is still being generated. */

import type { FieldDeltaEvent, FieldFinishEvent, FieldStartEvent } from '#lib/events/events.ts';

export type FieldEvent = FieldStartEvent | FieldDeltaEvent | FieldFinishEvent;
export type FieldPath = (string | number)[];
export type FieldTreeValue =
	string | number | boolean | null | FieldTreeValue[] | { [field_name: string]: FieldTreeValue };
export type FieldTree = { [field_name: string]: FieldTreeValue };

// Return the text that identifies a field path inside a set or map
export function field_path_key(field_path: FieldPath): string {
	return JSON.stringify(field_path);
}

// Return the list or object that directly holds the field at this path
function find_parent(field_tree: FieldTree, field_path: FieldPath): FieldTree | FieldTreeValue[] {
	let parent: FieldTree | FieldTreeValue[] = field_tree;
	for (const position of field_path.slice(0, -1)) {
		parent = (parent as FieldTree)[position] as FieldTree | FieldTreeValue[];
	}
	return parent;
}

/**
 * Apply one field event to a field tree, changing the tree in place.
 *
 * A string field starts empty and grows with each delta. A list or object starts
 * empty and fills through the events of its children. Every other field kind appears
 * when it finishes, because it arrives whole.
 */
export function apply_field_event(field_tree: FieldTree, field_event: FieldEvent): void {
	const field_path = field_event.data.field_path;
	const parent = find_parent(field_tree, field_path) as FieldTree;
	const position = field_path[field_path.length - 1];

	if (field_event.type === 'field-start') {
		const field_kind = field_event.data.field_kind;
		if (field_kind === 'string') parent[position] = '';
		else if (field_kind === 'object') parent[position] = {};
		else if (field_kind === 'list') parent[position] = [];
	} else if (field_event.type === 'field-delta') {
		parent[position] =
			((parent[position] as string | undefined) ?? '') + field_event.data.field_delta;
	} else if (field_event.data.field_kind !== 'object' && field_event.data.field_kind !== 'list') {
		parent[position] = field_event.data.field_value;
	}
}
