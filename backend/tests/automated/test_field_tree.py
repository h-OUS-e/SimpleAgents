import json

from app.streaming.field_parser import FieldParser, ParsedFieldFinish, ParsedFieldStart
from app.streaming.field_tree import FieldTree, apply_parsed_field_event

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


# Parse the text that has arrived so far and return the field tree its parsed field events build
def build_field_tree(structured_output_text: str, is_finished: bool = False) -> FieldTree:
	parser = FieldParser()
	parsed_field_events = parser.feed(structured_output_text)
	if is_finished:
		parsed_field_events.extend(parser.close())

	field_tree: FieldTree = {}
	for parsed_field_event in parsed_field_events:
		apply_parsed_field_event(field_tree, parsed_field_event)
	return field_tree


# ------------------------------------------------------------------
# Finished structured output
# ------------------------------------------------------------------


def test_rebuilds_the_whole_structured_output_once_every_field_finished():
	structured_output_text = json.dumps(ARTICLE_OUTLINE)

	assert build_field_tree(structured_output_text, is_finished=True) == ARTICLE_OUTLINE


def test_rebuilds_the_same_structured_output_whatever_the_pieces():
	parser = FieldParser()
	field_tree: FieldTree = {}

	# Feed the text one character at a time, which splits every field across pieces
	for character in json.dumps(ARTICLE_OUTLINE):
		for parsed_field_event in parser.feed(character):
			apply_parsed_field_event(field_tree, parsed_field_event)

	assert field_tree == ARTICLE_OUTLINE


# ------------------------------------------------------------------
# Unfinished structured output
# ------------------------------------------------------------------


def test_an_unfinished_string_holds_the_text_that_has_arrived():
	assert build_field_tree('{"title": "Rain at ni') == {"title": "Rain at ni"}


def test_a_started_string_holds_no_text_before_its_first_delta():
	assert build_field_tree('{"title": "') == {"title": ""}


def test_an_unfinished_number_is_left_out_until_it_finishes():
	assert build_field_tree('{"title": "Rain", "word_count": 12') == {"title": "Rain"}


def test_an_unfinished_list_holds_the_items_that_have_arrived():
	field_tree = build_field_tree('{"sections": [{"heading": "Wet", "key_points": ["pud')

	assert field_tree == {"sections": [{"heading": "Wet", "key_points": ["pud"]}]}


def test_adds_each_list_item_at_its_position():
	field_tree: FieldTree = {}
	parsed_field_events = [
		ParsedFieldStart(("word_counts",), "list"),
		ParsedFieldFinish(("word_counts", 0), "number", 120),
		ParsedFieldFinish(("word_counts", 1), "number", 80),
		ParsedFieldFinish(("word_counts",), "list", None),
	]

	for parsed_field_event in parsed_field_events:
		apply_parsed_field_event(field_tree, parsed_field_event)

	assert field_tree == {"word_counts": [120, 80]}
