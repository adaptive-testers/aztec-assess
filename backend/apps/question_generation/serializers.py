"""Serializers for chapter materials and question generation requests."""

from __future__ import annotations

from typing import cast

from rest_framework import serializers

from .models import ChapterMaterialLink, CourseMaterial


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
