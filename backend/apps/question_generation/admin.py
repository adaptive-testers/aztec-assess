from django.contrib import admin

from .models import (
    ChapterFileSearchIndex,
    ChapterMaterialLink,
    CourseMaterial,
    QuestionGenerationRateLimitOverride,
)


@admin.register(CourseMaterial)
class CourseMaterialAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "course",
        "original_filename",
        "processing_status",
        "file_size_bytes",
        "created_at",
    )
    list_filter = ("processing_status", "course")
    search_fields = ("original_filename", "storage_key")
    readonly_fields = ("created_at", "updated_at")


@admin.register(ChapterMaterialLink)
class ChapterMaterialLinkAdmin(admin.ModelAdmin):
    list_display = ("id", "chapter", "material", "file_search_document_name", "created_at")
    list_filter = ("chapter",)
    search_fields = ("file_search_document_name", "material__original_filename")


@admin.register(ChapterFileSearchIndex)
class ChapterFileSearchIndexAdmin(admin.ModelAdmin):
    list_display = ("chapter", "file_search_store_name", "updated_at")
    search_fields = ("file_search_store_name",)
    readonly_fields = ("created_at", "updated_at")


@admin.register(QuestionGenerationRateLimitOverride)
class QuestionGenerationRateLimitOverrideAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "is_active",
        "bypass_limits",
        "minute_limit",
        "day_limit",
        "updated_at",
    )
    list_filter = ("is_active", "bypass_limits")
    search_fields = ("user__email", "notes")
    readonly_fields = ("created_at", "updated_at")
