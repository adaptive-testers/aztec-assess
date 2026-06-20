from apps.question_generation.services.gemini import (
    GeminiQuestionGenerationError,
    _assert_generated_content_is_safe,
)


def test_generated_content_guard_rejects_meta_prompt_references() -> None:
    unsafe = [
        {
            "prompt": "According to the provided materials, what is a variable?",
            "choices": ["A", "B", "C", "D"],
            "correct_index": 0,
            "difficulty": "EASY",
        }
    ]
    try:
        _assert_generated_content_is_safe(unsafe)
    except GeminiQuestionGenerationError:
        pass
    else:  # pragma: no cover - defensive
        raise AssertionError("Expected GeminiQuestionGenerationError for unsafe generated text.")


def test_generated_content_guard_accepts_normal_question_text() -> None:
    safe = [
        {
            "prompt": "Which statement best defines photosynthesis?",
            "choices": [
                "Energy release in mitochondria",
                "Process converting light to chemical energy",
                "Diffusion of oxygen in blood",
                "Breakdown of proteins into amino acids",
            ],
            "correct_index": 1,
            "difficulty": "MEDIUM",
        }
    ]
    _assert_generated_content_is_safe(safe)
