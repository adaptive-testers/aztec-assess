from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework import serializers

from apps.question_generation.serializers import (
    ChapterMaterialCreateSerializer,
    QuestionGenerationRequestSerializer,
)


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


def test_generation_serializer_trims_instructions() -> None:
    serializer = QuestionGenerationRequestSerializer(
        data={"instructions": "  Focus on key formulas.  "}
    )
    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data["instructions"] == "Focus on key formulas."


def test_generation_serializer_rejects_control_characters() -> None:
    serializer = QuestionGenerationRequestSerializer(
        data={"instructions": "Focus\x00on this chapter"}
    )
    assert not serializer.is_valid()
    assert "instructions" in serializer.errors


@override_settings(QUESTION_GENERATION_UPLOAD_MAX_FILE_SIZE_BYTES=12)
def test_material_create_serializer_rejects_unsupported_extension() -> None:
    upload = SimpleUploadedFile("archive.zip", b"content", content_type="application/zip")
    serializer = ChapterMaterialCreateSerializer(data={"file": upload})
    assert not serializer.is_valid()
    assert "file" in serializer.errors


@override_settings(QUESTION_GENERATION_UPLOAD_MAX_FILE_SIZE_BYTES=4)
def test_material_create_serializer_rejects_oversized_upload() -> None:
    upload = SimpleUploadedFile("notes.txt", b"12345", content_type="text/plain")
    serializer = ChapterMaterialCreateSerializer(data={"file": upload})
    assert not serializer.is_valid()
    assert "file" in serializer.errors


@override_settings(QUESTION_GENERATION_UPLOAD_MAX_FILE_SIZE_BYTES=100)
def test_material_create_serializer_rejects_extension_mime_mismatch() -> None:
    upload = SimpleUploadedFile("notes.pdf", b"pdf-ish", content_type="text/plain")
    serializer = ChapterMaterialCreateSerializer(data={"file": upload})
    assert not serializer.is_valid()
    assert "file" in serializer.errors
