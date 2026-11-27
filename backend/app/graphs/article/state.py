"""Define the state and the input of the article graph."""

from typing import Annotated, Any, TypedDict

from pydantic import BaseModel, Field


class ArticleGraphInput(BaseModel):
	topic: str = Field(min_length=1)


# Merge section texts written in parallel, or clear them all when the update is None
def merge_section_texts(
	section_texts: dict[int, str] | None, section_texts_update: dict[int, str] | None
) -> dict[int, str]:
	if section_texts_update is None:
		return {}
	return {**(section_texts or {}), **section_texts_update}


class ArticleState(TypedDict, total=False):
	topic: str
	# Holds the article outline as plain data so any checkpointer can save it
	outline: dict[str, Any]
	# Holds the text of each section keyed by its position in the outline
	section_texts: Annotated[dict[int, str], merge_section_texts]
	article_text: str
