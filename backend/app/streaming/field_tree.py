"""Rebuild a structured output from parsed field events while it is still being generated."""

from app.streaming.field_parser import (
	FieldPath,
	FieldValue,
	ParsedFieldDelta,
	ParsedFieldEvent,
	ParsedFieldStart,
)

FieldTreeValue = FieldValue | list["FieldTreeValue"] | dict[str, "FieldTreeValue"]
FieldTree = dict[str, FieldTreeValue]
FieldTreeParent = FieldTree | list[FieldTreeValue]


# Return the field at this position of its parent
def _read_field_value(parent: FieldTreeParent, position: str | int) -> FieldTreeValue:
	if isinstance(parent, list):
		assert isinstance(position, int), f"list position {position!r} is not a number"
		return parent[position]

	assert isinstance(position, str), f"object position {position!r} is not a name"
	return parent[position]


# Return the list or object that directly holds the field at this path
def _find_parent(field_tree: FieldTree, field_path: FieldPath) -> FieldTreeParent:
	parent: FieldTreeParent = field_tree
	for position in field_path[:-1]:
		child = _read_field_value(parent, position)
		assert isinstance(child, dict | list), f"field path {field_path!r} passes through a value"
		parent = child
	return parent


# Set the field at this position of its parent, adding it to the end of a list when it is new
def _set_field_value(parent: FieldTreeParent, position: str | int, value: FieldTreeValue) -> None:
	if isinstance(parent, list):
		assert isinstance(position, int), f"list position {position!r} is not a number"
		if position == len(parent):
			parent.append(value)
		else:
			parent[position] = value
		return

	assert isinstance(position, str), f"object position {position!r} is not a name"
	parent[position] = value


def apply_parsed_field_event(field_tree: FieldTree, parsed_field_event: ParsedFieldEvent) -> None:
	"""Apply one parsed field event to a field tree, changing the tree in place.

	A string field starts empty and grows with each delta, so an unfinished string holds the
	text that has arrived. A list or object starts empty and fills through the events of its
	children. Every other field kind appears when it finishes, because it arrives whole.

	Args:
		field_tree: The structured output rebuilt so far, which starts as an empty dict.
		parsed_field_event: The next parsed field event of that structured output, in the
			order the field parser emitted it.
	"""
	field_path = parsed_field_event.field_path
	parent = _find_parent(field_tree, field_path)
	position = field_path[-1]

	# Add a string, list or object as soon as it starts, and every other field kind later
	if isinstance(parsed_field_event, ParsedFieldStart):
		field_kind = parsed_field_event.field_kind
		if field_kind == "string":
			_set_field_value(parent, position, "")
		elif field_kind == "object":
			_set_field_value(parent, position, {})
		elif field_kind == "list":
			_set_field_value(parent, position, [])
		return

	# Grow a string with each delta
	if isinstance(parsed_field_event, ParsedFieldDelta):
		text_so_far = _read_field_value(parent, position)
		assert isinstance(text_so_far, str), f"field {field_path!r} got a delta but is no string"
		_set_field_value(parent, position, text_so_far + parsed_field_event.field_delta)
		return

	# Set the finished value of every field kind but a list or object, which its children filled
	if parsed_field_event.field_kind not in ("object", "list"):
		_set_field_value(parent, position, parsed_field_event.field_value)
