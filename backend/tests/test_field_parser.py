import json

import pytest

from app.streaming.field_parser import (
	FieldParser,
	FieldParserError,
	ParsedFieldDelta,
	ParsedFieldEvent,
	ParsedFieldFinish,
	ParsedFieldStart,
)

ARTICLE_OUTLINE = {
	"title": 'Rain "at" night\n',
	"sections": [
		{"heading": "Café \U0001f600", "key_points": ["wet", "dark"], "word_count": 120},
		{"heading": "", "key_points": [], "word_count": -3.5e2},
	],
	"published": False,
	"editor": None,
	"tags": {},
}


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


# Feed the pieces in order and return every parsed field event
def parse_pieces(pieces: list[str]) -> list[ParsedFieldEvent]:
	parser = FieldParser()
	events: list[ParsedFieldEvent] = []
	for piece in pieces:
		events.extend(parser.feed(piece))
	events.extend(parser.close())
	return events


# Join neighbouring deltas of the same field so piece boundaries do not matter
def merge_deltas(events: list[ParsedFieldEvent]) -> list[ParsedFieldEvent]:
	merged: list[ParsedFieldEvent] = []
	for event in events:
		previous = merged[-1] if merged else None
		if (
			isinstance(event, ParsedFieldDelta)
			and isinstance(previous, ParsedFieldDelta)
			and previous.field_path == event.field_path
		):
			merged[-1] = ParsedFieldDelta(
				event.field_path, previous.field_delta + event.field_delta
			)
		else:
			merged.append(event)
	return merged


# Rebuild the structured output from parsed field events alone
def rebuild_value(events: list[ParsedFieldEvent]) -> dict:
	root: dict = {}

	def set_at(field_path: tuple, value: object) -> None:
		parent = root
		for position in field_path[:-1]:
			parent = parent[position]
		last_position = field_path[-1]
		if isinstance(parent, list):
			assert last_position == len(parent)
			parent.append(value)
		else:
			parent[last_position] = value

	for event in events:
		if isinstance(event, ParsedFieldStart) and event.field_kind in ("object", "list"):
			set_at(event.field_path, {} if event.field_kind == "object" else [])
		elif isinstance(event, ParsedFieldFinish) and event.field_kind not in ("object", "list"):
			set_at(event.field_path, event.field_value)
	return root


# ------------------------------------------------------------------
# Field events
# ------------------------------------------------------------------


def test_emits_start_delta_and_finish_for_a_string_field():
	events = parse_pieces(['{"title": "Rai', 'ny day"}'])

	assert events == [
		ParsedFieldStart(("title",), "string"),
		ParsedFieldDelta(("title",), "Rai"),
		ParsedFieldDelta(("title",), "ny day"),
		ParsedFieldFinish(("title",), "string", "Rainy day"),
	]


def test_emits_start_and_finish_for_nested_lists_and_objects():
	events = parse_pieces(['{"scenes": [{"duration_seconds": 4}]}'])

	assert events == [
		ParsedFieldStart(("scenes",), "list"),
		ParsedFieldStart(("scenes", 0), "object"),
		ParsedFieldStart(("scenes", 0, "duration_seconds"), "number"),
		ParsedFieldFinish(("scenes", 0, "duration_seconds"), "number", 4),
		ParsedFieldFinish(("scenes", 0), "object", None),
		ParsedFieldFinish(("scenes",), "list", None),
	]


def test_emits_no_delta_for_an_empty_string():
	events = parse_pieces(['{"heading": ""}'])

	assert events == [
		ParsedFieldStart(("heading",), "string"),
		ParsedFieldFinish(("heading",), "string", ""),
	]


def test_starts_a_string_field_before_its_closing_quote_arrives():
	parser = FieldParser()

	events = parser.feed('{"title": "Rai')

	assert events == [
		ParsedFieldStart(("title",), "string"),
		ParsedFieldDelta(("title",), "Rai"),
	]


@pytest.mark.parametrize(
	("number_text", "expected_value"),
	[("0", 0), ("-12", -12), ("3.25", 3.25), ("1e3", 1000.0), ("-2.5E-1", -0.25)],
)
def test_reads_numbers(number_text: str, expected_value: int | float):
	events = parse_pieces([f'{{"count": {number_text}}}'])

	finish = events[-1]
	assert finish == ParsedFieldFinish(("count",), "number", expected_value)
	assert type(finish.field_value) is type(expected_value)


def test_reads_booleans_and_null():
	events = parse_pieces(['{"a": true, "b": false, "c": null}'])

	finishes = [event for event in events if isinstance(event, ParsedFieldFinish)]
	assert finishes == [
		ParsedFieldFinish(("a",), "boolean", True),
		ParsedFieldFinish(("b",), "boolean", False),
		ParsedFieldFinish(("c",), "null", None),
	]


def test_numbers_list_indexes_in_order():
	events = parse_pieces(['{"tags": ["a", "b", "c"]}'])

	started_paths = [event.field_path for event in events if isinstance(event, ParsedFieldStart)]
	assert started_paths == [("tags",), ("tags", 0), ("tags", 1), ("tags", 2)]


# ------------------------------------------------------------------
# Piece boundaries
# ------------------------------------------------------------------


def test_gives_the_same_events_wherever_the_text_is_split():
	text = json.dumps(ARTICLE_OUTLINE)
	whole_text_events = merge_deltas(parse_pieces([text]))

	for split_index in range(1, len(text)):
		split_events = parse_pieces([text[:split_index], text[split_index:]])
		assert merge_deltas(split_events) == whole_text_events, split_index


def test_gives_the_same_events_one_character_at_a_time():
	text = json.dumps(ARTICLE_OUTLINE, indent=2)

	assert merge_deltas(parse_pieces(list(text))) == merge_deltas(parse_pieces([text]))


@pytest.mark.parametrize("ensure_ascii", [True, False])
def test_rebuilds_the_structured_output_from_events(ensure_ascii: bool):
	text = json.dumps(ARTICLE_OUTLINE, ensure_ascii=ensure_ascii)

	assert rebuild_value(parse_pieces(list(text))) == ARTICLE_OUTLINE


def test_joins_a_surrogate_pair_split_across_pieces():
	text = '{"emoji": "\\ud83d\\ude00"}'

	for split_index in range(1, len(text)):
		events = parse_pieces([text[:split_index], text[split_index:]])
		assert events[-1] == ParsedFieldFinish(("emoji",), "string", "\U0001f600"), split_index


def test_decodes_escapes_split_across_pieces():
	events = parse_pieces(['{"text": "line\\', 'nquote\\"tab\\', "t\\u00", 'e9"}'])

	assert events[-1] == ParsedFieldFinish(("text",), "string", 'line\nquote"tab\té')


def test_replaces_a_surrogate_that_has_no_pair():
	events = parse_pieces(['{"text": "a\\ud83db\\ude00"}'])

	assert events[-1] == ParsedFieldFinish(("text",), "string", "a�b�")


def test_decodes_escapes_inside_keys():
	events = parse_pieces(['{"caf\\u00e9": 1}'])

	assert events[-1] == ParsedFieldFinish(("café",), "number", 1)


# ------------------------------------------------------------------
# Malformed structured output
# ------------------------------------------------------------------


@pytest.mark.parametrize(
	"text",
	[
		'{"a": 1,}',
		'{"a" 1}',
		'{"a": tru}',
		'{"a": 01}',
		'{"a": 1.}',
		'{"a": [1, ]}',
		'{"a": [1}',
		'{"a": "line\nbreak"}',
		'{"a": "\\x"}',
		'{"a": "\\u12g4"}',
		'{"a": 1} extra',
		"{a: 1}",
	],
)
def test_raises_on_malformed_text(text: str):
	with pytest.raises(FieldParserError):
		parse_pieces([text])


@pytest.mark.parametrize("text", ["", '{"a": "unfinished', '{"a": [1, 2', '{"a": 1'])
def test_raises_when_the_text_ends_early(text: str):
	parser = FieldParser()
	parser.feed(text)

	with pytest.raises(FieldParserError):
		parser.close()


def test_reports_the_character_where_the_text_is_malformed():
	parser = FieldParser()
	parser.feed('{"a": ')

	with pytest.raises(FieldParserError) as raised:
		parser.feed("1, x}")

	assert raised.value.position == 9
