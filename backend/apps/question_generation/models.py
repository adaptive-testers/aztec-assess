"""Models for chapter-scoped question-generation materials and search indexes."""

import uuid

from django.conf import settings
from django.db import models


class MaterialProcessingStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    PROCESSING = "PROCESSING", "Processing"
    READY = "READY", "Ready"
    FAILED = "FAILED", "Failed"


class CourseMaterial(models.Model):
    """Course-owned source material used for AI question generation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    course = models.ForeignKey(
        "courses.Course",
        on_delete=models.CASCADE,
        related_name="question_generation_materials",
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="uploaded_question_generation_materials",
    )
    original_filename = models.CharField(max_length=512)
    storage_key = models.CharField(
        max_length=1024,
        help_text="Object key in GCS bucket or relative key under MEDIA_ROOT in local mode.",
    )
    mime_type = models.CharField(max_length=128, blank=True)
    file_size_bytes = models.PositiveIntegerField(default=0)
    processing_status = models.CharField(
        max_length=16,
        choices=MaterialProcessingStatus.choices,
        default=MaterialProcessingStatus.PENDING,
        db_index=True,
    )
    processing_error = models.TextField(blank=True)
    gemini_file_name = models.CharField(
        max_length=255,
        blank=True,
        help_text="Gemini API file resource name (for example: files/abc123).",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["course", "processing_status"]),
        ]

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.original_filename} ({self.processing_status})"


class ChapterMaterialLink(models.Model):
    """Links a course-owned material to a chapter for chapter-scoped generation."""

    chapter = models.ForeignKey(
        "quizzes.Chapter",
        on_delete=models.CASCADE,
        related_name="question_generation_material_links",
    )
    material = models.ForeignKey(
        CourseMaterial,
        on_delete=models.CASCADE,
        related_name="chapter_links",
    )
    file_search_document_name = models.CharField(
        max_length=512,
        blank=True,
        default="",
        help_text=(
            "Gemini File Search document resource name returned when this "
            "material was imported into the chapter store (matches grounding "
            "RetrievedContext.documentName)."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("chapter", "material")
        indexes = [
            models.Index(fields=["chapter", "created_at"]),
        ]


class ChapterFileSearchIndex(models.Model):
    """File Search store mapping per chapter."""

    chapter = models.OneToOneField(
        "quizzes.Chapter",
        on_delete=models.CASCADE,
        related_name="question_generation_index",
    )
    file_search_store_name = models.CharField(max_length=255, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.chapter.pk}: {self.file_search_store_name}"


class QuestionGenerationRateLimitOverride(models.Model):
    """Per-user override for AI question-generation rate limits."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="question_generation_rate_limit_override",
    )
    is_active = models.BooleanField(default=True)
    bypass_limits = models.BooleanField(default=False)
    minute_limit = models.PositiveIntegerField(null=True, blank=True)
    day_limit = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["user__id"]

    def __str__(self) -> str:  # pragma: no cover
        return f"Rate override for user={self.user.pk} active={self.is_active}"
