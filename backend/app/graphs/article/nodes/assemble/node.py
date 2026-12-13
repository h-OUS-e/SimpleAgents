"""Define the assemble node, which joins the section texts into the article."""

from typing import Any

from app.graphs.article.state import ArticleState

ASSEMBLE_NODE_NAME = "assemble"


# Join the title and the section texts into the article, in outline order
def assemble_article(state: ArticleState) -> dict[str, Any]:
	outline = state["outline"]
	section_texts = state.get("section_texts", {})

	article_parts = [f"# {outline['title']}"]
	for section_index, section in enumerate(outline["sections"]):
		article_parts.append(f"## {section['heading']}")
		article_parts.append(section_texts.get(section_index, "").strip())

	return {"article_text": "\n\n".join(article_parts)}
