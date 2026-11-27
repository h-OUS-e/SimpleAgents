"""Define the nodes and edges of the article graph that do not call a model."""

from typing import Any

from langgraph.types import Send

from app.graphs.article.agents.writer.agent import WRITER_AGENT_NAME, WriterInput
from app.graphs.article.state import ArticleState


# Start one writer task per section of the outline, all in parallel
def start_section_writers(state: ArticleState) -> list[Send]:
	outline = state["outline"]
	section_headings = [section["heading"] for section in outline["sections"]]

	return [
		Send(
			WRITER_AGENT_NAME,
			WriterInput(
				article_title=outline["title"],
				section_headings=section_headings,
				section_index=section_index,
				section_heading=section["heading"],
				section_key_points=section["key_points"],
			),
		)
		for section_index, section in enumerate(outline["sections"])
	]


# Join the title and the section texts into the article, in outline order
def assemble_article(state: ArticleState) -> dict[str, Any]:
	outline = state["outline"]
	section_texts = state.get("section_texts", {})

	article_parts = [f"# {outline['title']}"]
	for section_index, section in enumerate(outline["sections"]):
		article_parts.append(f"## {section['heading']}")
		article_parts.append(section_texts.get(section_index, "").strip())

	return {"article_text": "\n\n".join(article_parts)}
