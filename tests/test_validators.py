from utils.validators import validate_answers

QUESTIONS = ["Q1", "Q2"]


def test_valid_answers_pass():
    result = validate_answers(
        answers=["this answer has exactly five words", "another answer with six words here"],
        questions=QUESTIONS,
        word_min=5,
        word_max=60,
    )
    assert result.valid is True
    assert result.errors == []


def test_too_short_answer_flagged():
    result = validate_answers(
        answers=["too short", "this answer has exactly five words"],
        questions=QUESTIONS,
        word_min=5,
        word_max=60,
    )
    assert result.valid is False
    assert len(result.errors) == 1
    assert "too short" in result.errors[0]


def test_too_long_answer_flagged():
    result = validate_answers(
        answers=[" ".join(["word"] * 61), "this answer has exactly five words"],
        questions=QUESTIONS,
        word_min=5,
        word_max=60,
    )
    assert result.valid is False
    assert "too long" in result.errors[0]
