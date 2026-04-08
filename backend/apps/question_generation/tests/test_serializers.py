from rest_framework import serializers

from apps.question_generation.serializers import QuestionGenerationRequestSerializer


def test_generation_serializer_defaults_question_count() -> None:
    serializer = QuestionGenerationRequestSerializer(data={})
    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data["question_count"] == 5
    assert serializer.validated_data["instructions"] == ""


def test_generation_serializer_rejects_out_of_range_count() -> None:
    serializer = QuestionGenerationRequestSerializer(
        data={"instructions": "Focus on chapter recap", "question_count": 26}
    )
    assert not serializer.is_valid()
    assert "question_count" in serializer.errors
    error = serializer.errors["question_count"][0]
    assert isinstance(error, serializers.ErrorDetail)
