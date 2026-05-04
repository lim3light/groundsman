from dataclasses import dataclass
from typing import List


@dataclass
class ValidationResult:
    valid: bool
    errors: List[str]


def word_count(text: str) -> int:
    """Count words in a string."""
    return len(text.strip().split())


def validate_answers(
    answers: List[str],
    questions: List[str],
    word_min: int = 5,
    word_max: int = 60,
) -> ValidationResult:
    """
    Validate a list of answers against word count constraints.
    Returns a ValidationResult with a list of human-readable errors.
    """
    errors: List[str] = []

    for i, (question, answer) in enumerate(zip(questions, answers), start=1):
        count = word_count(answer)
        if count < word_min:
            errors.append(
                f"Question {i}: answer too short ({count} word(s)). "
                f"Minimum is {word_min} words."
            )
        elif count > word_max:
            errors.append(
                f"Question {i}: answer too long ({count} words). "
                f"Maximum is {word_max} words."
            )

    return ValidationResult(valid=len(errors) == 0, errors=errors)
