"""Provide a decision model that answers with scripted probabilities, so tests ask no real one."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from app.utils.decision_models import DecisionModelError

# Explains the failure of every choice question of a fake decision model that fails
FAILED_DECISION_ERROR_MESSAGE = "the fake decision model gave no answer"


# Holds one choice question a fake decision model was asked
@dataclass(frozen=True)
class ReceivedChoiceQuestion:
	decision_input: str
	instructions: str
	criteria: dict[str, str]


@dataclass
class FakeDecisionModel:
	"""Answer every choice question with the same probabilities, or fail every one."""

	# Holds how probable each option is, which every answer repeats
	probabilities: dict[str, float]
	# Says whether every choice question fails as one the decision model did not answer
	fails: bool = False
	# Records every choice question, in the order they were asked
	received_questions: list[ReceivedChoiceQuestion] = field(default_factory=list)

	async def ask_choice(
		self, decision_input: str, instructions: str, criteria: Mapping[str, str]
	) -> dict[str, float]:
		self.received_questions.append(
			ReceivedChoiceQuestion(decision_input, instructions, dict(criteria))
		)
		if self.fails:
			raise DecisionModelError(FAILED_DECISION_ERROR_MESSAGE)
		return dict(self.probabilities)
