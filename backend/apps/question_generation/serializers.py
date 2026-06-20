"""Serializers for chapter materials and question generation requests."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from django.conf import settings
from rest_framework import serializers

from .models import ChapterMaterialLink, CourseMaterial

_ALLOWED_CONTROL_CHARS = {"\n", "\r", "\t"}
_EXTENSION_TO_MIME: dict[str, set[str]] = {
    "pdf": {"application/pdf"},
    "txt": {"text/plain"},
    "md": {"text/markdown", "text/plain"},
    "docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
}


def _has_disallowed_control_char(value: str) -> bool:
    for char in value:
        if char in _ALLOWED_CONTROL_CHARS:
            continue
        if ord(char) < 32 or ord(char) == 127:
            return True
    return False


class CourseMaterialSerializer(serializers.ModelSerializer):
    chapter_ids = serializers.SerializerMethodField()

    class Meta:
        model = CourseMaterial
        fields = (
            "id",
            "original_filename",
            "mime_type",
            "file_size_bytes",
            "processing_status",
            "processing_error",
            "chapter_ids",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_chapter_ids(self, obj: CourseMaterial) -> list[int]:
        values = ChapterMaterialLink.objects.filter(material=obj).values_list(
            "chapter_id",
            flat=True,
        )
        return cast("list[int]", list(values))


class ChapterMaterialCreateSerializer(serializers.Serializer):
    file = serializers.FileField(required=False)
    material_id = serializers.UUIDField(required=False)

    def validate_file(self, file_obj: object) -> object:
        upload = cast("Any", file_obj)
        raw_name = str(getattr(upload, "name", "") or "").strip()
        if not raw_name:
            raise serializers.ValidationError("Uploaded file must include a filename.")
        if _has_disallowed_control_char(raw_name):
            raise serializers.ValidationError("Filename contains invalid control characters.")

        max_size = int(getattr(settings, "QUESTION_GENERATION_UPLOAD_MAX_FILE_SIZE_BYTES", 0))
        size = int(getattr(upload, "size", 0) or 0)
        if max_size > 0 and size > max_size:
            raise serializers.ValidationError(
                f"File exceeds maximum allowed size ({max_size} bytes)."
            )

        suffix = Path(raw_name).suffix.lower().lstrip(".")
        allowed_extensions = set(_EXTENSION_TO_MIME)
        if suffix not in allowed_extensions:
            raise serializers.ValidationError(
                f"Unsupported file extension '.{suffix or 'unknown'}'."
            )

        content_type = str(getattr(upload, "content_type", "") or "").strip().lower()
        allowed_mimes = {mime for mimes in _EXTENSION_TO_MIME.values() for mime in mimes}
        if content_type and content_type not in allowed_mimes:
            raise serializers.ValidationError(f"Unsupported MIME type '{content_type}'.")

        expected_for_extension = _EXTENSION_TO_MIME.get(suffix, set())
        if content_type and expected_for_extension and content_type not in expected_for_extension:
            raise serializers.ValidationError(
                f"MIME type '{content_type}' does not match extension '.{suffix}'."
            )
        return file_obj

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        file_obj = attrs.get("file")
        material_id = attrs.get("material_id")
        if bool(file_obj) == bool(material_id):
            raise serializers.ValidationError(
                "Provide exactly one of `file` or `material_id`."
            )
        return attrs


class QuestionGenerationRequestSerializer(serializers.Serializer):
    instructions = serializers.CharField(
        max_length=2000,
        required=False,
        allow_blank=True,
        default="",
    )
    question_count = serializers.IntegerField(min_value=1, max_value=25, default=5)

    def validate_instructions(self, value: str) -> str:
        cleaned = value.strip()
        if _has_disallowed_control_char(cleaned):
            raise serializers.ValidationError(
                "Instructions contain unsupported control characters."
            )
        return cleaned


class CitationSerializer(serializers.Serializer):
    """Grounding citation for AI-generated questions (File Search / web)."""

    title = serializers.CharField()
    uri = serializers.CharField(required=False, allow_blank=True)
    source = serializers.CharField(required=False, allow_blank=True)  # type: ignore[assignment]
    document_name = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=512,
    )
    snippet = serializers.CharField(required=False, allow_blank=True, max_length=16000)
    page_label = serializers.CharField(required=False, allow_blank=True, max_length=32)


class GeneratedQuestionSerializer(serializers.Serializer):
    prompt = serializers.CharField()
    choices = serializers.ListField(child=serializers.CharField(), min_length=4, max_length=4)
    correct_index = serializers.IntegerField(min_value=0, max_value=3)
    difficulty = serializers.ChoiceField(choices=["EASY", "MEDIUM", "HARD"])
    citations = CitationSerializer(many=True, required=False)


class QuestionGenerationResponseSerializer(serializers.Serializer):
    """Structured generate response: questions plus shared retrieval citations."""

    questions = GeneratedQuestionSerializer(many=True)
    citations = CitationSerializer(many=True)
