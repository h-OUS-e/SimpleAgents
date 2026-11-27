"""Parse structured output JSON into parsed field events while the text is still arriving."""

import re
from dataclasses import dataclass
from enum import Enum, auto
from typing import Literal

FieldPath = tuple[str | int, ...]
FieldKind = Literal["string", "number", "boolean", "null", "list", "object"]
FieldValue = str | int | float | bool | None


# ------------------------------------------------------------------
# Parsed field events
# ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParsedFieldStart:
	field_path: FieldPath
	field_kind: FieldKind


@dataclass(frozen=True, slots=True)
class ParsedFieldDelta:
	field_path: FieldPath
	field_delta: str


@dataclass(frozen=True, slots=True)
class ParsedFieldFinish:
	field_path: FieldPath
	field_kind: FieldKind
	field_value: FieldValue


ParsedFieldEvent = ParsedFieldStart | ParsedFieldDelta | ParsedFieldFinish


class FieldParserError(ValueError):
	"""Report structured output text that is not valid JSON."""

	def __init__(self, reason: str, position: int) -> None:
		super().__init__(f"{reason} at character {position}")
		self.reason = reason
		self.position = position


# ------------------------------------------------------------------
# Parser internals
# ------------------------------------------------------------------


class _Mode(Enum):
	VALUE = auto()
	STRING = auto()
	KEY = auto()
	NUMBER = auto()
	LITERAL = auto()
	AFTER_VALUE = auto()
	OBJECT_START = auto()
	KEY_EXPECTED = auto()
	COLON = auto()
	LIST_START = auto()
	DONE = auto()


@dataclass(slots=True)
class _Container:
	field_kind: Literal["object", "list"]
	# Holds the key or index of the child value currently being read
	child_position: str | int | None = None


_WHITESPACE = " \t\n\r"
_NUMBER_CHARACTERS = "0123456789+-.eE"
_LITERAL_VALUES: dict[str, tuple[FieldKind, FieldValue]] = {
	"true": ("boolean", True),
	"false": ("boolean", False),
	"null": ("null", None),
}
_SIMPLE_ESCAPES = {
	'"': '"',
	"\\": "\\",
	"/": "/",
	"b": "\b",
	"f": "\f",
	"n": "\n",
	"r": "\r",
	"t": "\t",
}
_REPLACEMENT_CHARACTER = "�"
_PLAIN_STRING_RUN = re.compile(r'[^"\\\x00-\x1f]+')
_NUMBER_PATTERN = re.compile(r"-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?")


# ------------------------------------------------------------------
# Field parser
# ------------------------------------------------------------------


class FieldParser:
	"""Turn pieces of structured output JSON into parsed field events in a single pass.

	Every character is read once. A string field emits a delta for each piece of text
	that arrives before its closing quote. The root value is not a field, so it emits
	no events of its own.
	"""

	def __init__(self) -> None:
		self._mode = _Mode.VALUE
		self._containers: list[_Container] = []
		self._consumed_length = 0
		self._events: list[ParsedFieldEvent] = []

		# String and key reading state
		self._string_parts: list[str] = []
		self._pending_delta_parts: list[str] = []
		self._escape_pending = False
		self._unicode_digits: str | None = None
		self._high_surrogate: int | None = None

		# Number and literal reading state
		self._scalar_characters: list[str] = []

	def feed(self, text: str) -> list[ParsedFieldEvent]:
		"""Read the next piece of text and return the parsed field events it produced.

		Args:
			text: The next piece of structured output JSON, of any length.

		Returns:
			Parsed field events in the order the fields appear in the text.

		Raises:
			FieldParserError: The text is not valid JSON at the reported character.
		"""
		self._events = []
		index = 0
		length = len(text)

		# Read every character once, letting the current mode decide how far to advance
		while index < length:
			if self._mode in (_Mode.STRING, _Mode.KEY):
				index = self._read_string(text, index)
			elif self._mode is _Mode.NUMBER:
				index = self._read_number(text, index)
			elif self._mode is _Mode.LITERAL:
				index = self._read_literal(text, index)
			else:
				index = self._read_structure(text, index)

		# Emit the text of a string field that is still open as one delta
		self._consumed_length += length
		self._flush_pending_delta()

		return self._events

	def close(self) -> list[ParsedFieldEvent]:
		"""Finish parsing and return any last parsed field events.

		Raises:
			FieldParserError: The text ended before the structured output was complete.
		"""
		self._events = []

		# Finish a root number, which has no closing character of its own
		if self._mode is _Mode.NUMBER and not self._containers:
			self._finish_number(self._consumed_length)

		if self._mode is not _Mode.DONE:
			raise FieldParserError(
				"structured output ended before it was complete", self._consumed_length
			)

		return self._events

	# ------------------------------------------------------------------
	# Structure reading
	# ------------------------------------------------------------------

	# Read one character that sits between values and return the next index
	def _read_structure(self, text: str, index: int) -> int:
		character = text[index]
		if character in _WHITESPACE:
			return index + 1

		mode = self._mode
		position = self._consumed_length + index

		if mode is _Mode.VALUE:
			self._start_value(character, position)
		elif mode is _Mode.LIST_START:
			if character == "]":
				self._finish_container("list", position)
			else:
				self._start_value(character, position)
		elif mode is _Mode.OBJECT_START:
			if character == "}":
				self._finish_container("object", position)
			elif character == '"':
				self._start_string(_Mode.KEY)
			else:
				raise FieldParserError("expected a key or the end of the object", position)
		elif mode is _Mode.KEY_EXPECTED:
			if character != '"':
				raise FieldParserError("expected a key", position)
			self._start_string(_Mode.KEY)
		elif mode is _Mode.COLON:
			if character != ":":
				raise FieldParserError("expected a colon after the key", position)
			self._mode = _Mode.VALUE
		elif mode is _Mode.AFTER_VALUE:
			self._read_after_value(character, position)
		else:
			raise FieldParserError("text found after the structured output ended", position)

		return index + 1

	# Handle the comma or closing bracket that follows a finished value
	def _read_after_value(self, character: str, position: int) -> None:
		container_kind = self._containers[-1].field_kind
		if character == ",":
			self._mode = _Mode.KEY_EXPECTED if container_kind == "object" else _Mode.VALUE
		elif character == "}" and container_kind == "object":
			self._finish_container("object", position)
		elif character == "]" and container_kind == "list":
			self._finish_container("list", position)
		else:
			raise FieldParserError("expected a comma or a closing bracket", position)

	# Open the value that begins with this character and emit its start
	def _start_value(self, character: str, position: int) -> None:
		# Advance the index of the list this value belongs to
		if self._containers and self._containers[-1].field_kind == "list":
			container = self._containers[-1]
			previous_index = container.child_position
			container.child_position = 0 if previous_index is None else int(previous_index) + 1

		if character == '"':
			self._emit_start("string")
			self._start_string(_Mode.STRING)
		elif character == "{":
			self._emit_start("object")
			self._containers.append(_Container("object"))
			self._mode = _Mode.OBJECT_START
		elif character == "[":
			self._emit_start("list")
			self._containers.append(_Container("list"))
			self._mode = _Mode.LIST_START
		elif character == "-" or character.isdigit():
			self._emit_start("number")
			self._scalar_characters = [character]
			self._mode = _Mode.NUMBER
		elif character in "tf":
			self._emit_start("boolean")
			self._scalar_characters = [character]
			self._mode = _Mode.LITERAL
		elif character == "n":
			self._emit_start("null")
			self._scalar_characters = [character]
			self._mode = _Mode.LITERAL
		else:
			raise FieldParserError("expected a value", position)

	# Close the innermost list or object and emit its finish
	def _finish_container(self, field_kind: Literal["object", "list"], position: int) -> None:
		if not self._containers or self._containers[-1].field_kind != field_kind:
			raise FieldParserError("closing bracket does not match the open one", position)
		self._containers.pop()
		self._emit_finish(field_kind, None)

	# ------------------------------------------------------------------
	# String reading
	# ------------------------------------------------------------------

	# Reset the string state and enter string or key mode
	def _start_string(self, mode: _Mode) -> None:
		self._string_parts = []
		self._pending_delta_parts = []
		self._escape_pending = False
		self._unicode_digits = None
		self._high_surrogate = None
		self._mode = mode

	# Read as much of a string or key as this piece of text holds and return the next index
	def _read_string(self, text: str, index: int) -> int:
		character = text[index]

		# Collect the four hexadecimal digits of a unicode escape
		if self._unicode_digits is not None:
			self._unicode_digits += character
			if len(self._unicode_digits) == 4:
				self._decode_unicode_escape(self._consumed_length + index)
			return index + 1

		# Resolve the character that follows a backslash
		if self._escape_pending:
			self._escape_pending = False
			if character == "u":
				self._unicode_digits = ""
			elif character in _SIMPLE_ESCAPES:
				self._replace_unpaired_surrogate()
				self._append_string_text(_SIMPLE_ESCAPES[character])
			else:
				raise FieldParserError("unknown escape sequence", self._consumed_length + index)
			return index + 1

		# Take a whole run of ordinary characters in one step
		plain_run = _PLAIN_STRING_RUN.match(text, index)
		if plain_run is not None:
			self._replace_unpaired_surrogate()
			self._append_string_text(plain_run.group())
			return plain_run.end()

		if character == '"':
			self._replace_unpaired_surrogate()
			self._finish_string()
		elif character == "\\":
			self._escape_pending = True
		else:
			raise FieldParserError(
				"control character inside a string", self._consumed_length + index
			)
		return index + 1

	# Turn four collected hexadecimal digits into text, joining surrogate pairs
	def _decode_unicode_escape(self, position: int) -> None:
		try:
			code_point = int(self._unicode_digits or "", 16)
		except ValueError:
			raise FieldParserError("invalid unicode escape", position) from None
		self._unicode_digits = None

		# Join a low surrogate with the high surrogate that came before it
		high_surrogate = self._high_surrogate
		is_low_surrogate = 0xDC00 <= code_point <= 0xDFFF
		if high_surrogate is not None and is_low_surrogate:
			self._high_surrogate = None
			joined = 0x10000 + ((high_surrogate - 0xD800) << 10) + (code_point - 0xDC00)
			self._append_string_text(chr(joined))
			return

		# Hold a high surrogate until the next escape shows whether it has a pair
		self._replace_unpaired_surrogate()
		if 0xD800 <= code_point <= 0xDBFF:
			self._high_surrogate = code_point
		elif is_low_surrogate:
			self._append_string_text(_REPLACEMENT_CHARACTER)
		else:
			self._append_string_text(chr(code_point))

	# Emit the replacement character for a high surrogate that never got its pair
	def _replace_unpaired_surrogate(self) -> None:
		if self._high_surrogate is not None:
			self._high_surrogate = None
			self._append_string_text(_REPLACEMENT_CHARACTER)

	# Record decoded text for the open string, and queue it as a delta for a string field
	def _append_string_text(self, decoded_text: str) -> None:
		self._string_parts.append(decoded_text)
		if self._mode is _Mode.STRING:
			self._pending_delta_parts.append(decoded_text)

	# Close the open string, storing it as a key or emitting it as a finished field
	def _finish_string(self) -> None:
		string_value = "".join(self._string_parts)
		self._string_parts = []

		if self._mode is _Mode.KEY:
			self._containers[-1].child_position = string_value
			self._mode = _Mode.COLON
			return

		self._flush_pending_delta()
		self._emit_finish("string", string_value)

	# Emit the queued text of the open string field as a single delta
	def _flush_pending_delta(self) -> None:
		if not self._pending_delta_parts:
			return
		field_delta = "".join(self._pending_delta_parts)
		self._pending_delta_parts = []
		field_path = self._current_field_path()
		if field_path:
			self._events.append(ParsedFieldDelta(field_path, field_delta))

	# ------------------------------------------------------------------
	# Number and literal reading
	# ------------------------------------------------------------------

	# Collect number characters, finishing the number at the first other character
	def _read_number(self, text: str, index: int) -> int:
		character = text[index]
		if character in _NUMBER_CHARACTERS:
			self._scalar_characters.append(character)
			return index + 1

		# Leave the closing character unread so structure reading handles it next
		self._finish_number(self._consumed_length + index)
		return index

	# Validate the collected number text and emit it as a finished field
	def _finish_number(self, position: int) -> None:
		number_text = "".join(self._scalar_characters)
		self._scalar_characters = []
		if _NUMBER_PATTERN.fullmatch(number_text) is None:
			raise FieldParserError("invalid number", position)

		is_integer = number_text.lstrip("-").isdigit()
		self._emit_finish("number", int(number_text) if is_integer else float(number_text))

	# Collect the characters of true, false, or null, finishing on the last one
	def _read_literal(self, text: str, index: int) -> int:
		self._scalar_characters.append(text[index])
		literal_text = "".join(self._scalar_characters)

		if literal_text in _LITERAL_VALUES:
			field_kind, field_value = _LITERAL_VALUES[literal_text]
			self._scalar_characters = []
			self._emit_finish(field_kind, field_value)
		elif not any(literal.startswith(literal_text) for literal in _LITERAL_VALUES):
			raise FieldParserError("expected true, false, or null", self._consumed_length + index)

		return index + 1

	# ------------------------------------------------------------------
	# Event emitting
	# ------------------------------------------------------------------

	# Return the field path of the value currently being read
	def _current_field_path(self) -> FieldPath:
		return tuple(container.child_position for container in self._containers)

	# Emit the start of the value being opened, unless it is the root value
	def _emit_start(self, field_kind: FieldKind) -> None:
		field_path = self._current_field_path()
		if field_path:
			self._events.append(ParsedFieldStart(field_path, field_kind))

	# Emit the finish of the value just closed and choose the mode that follows it
	def _emit_finish(self, field_kind: FieldKind, field_value: FieldValue) -> None:
		field_path = self._current_field_path()
		if field_path:
			self._events.append(ParsedFieldFinish(field_path, field_kind, field_value))
		self._mode = _Mode.AFTER_VALUE if self._containers else _Mode.DONE
