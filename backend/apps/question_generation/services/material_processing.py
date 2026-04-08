"""Material processing workflow for Gemini File Search indexing."""

from __future__ import annotations

from typing import TYPE_CHECKING

from apps.question_generation.models import (
    ChapterMaterialLink,
    CourseMaterial,
    MaterialProcessingStatus,
)
from apps.question_generation.services import gemini, storage

if TYPE_CHECKING:
    from apps.quizzes.models import Chapter


def process_material_for_chapter(*, material: CourseMaterial, chapter: Chapter) -> None:
    material.processing_status = MaterialProcessingStatus.PROCESSING
    material.processing_error = ""
    material.save(update_fields=["processing_status", "processing_error", "updated_at"])

    try:
        data = storage.read_material_file(material.storage_key)
        gemini_file_name = gemini.upload_file_to_gemini(
            file_bytes=data,
            mime_type=material.mime_type,
            display_name=material.original_filename,
        )
        store = gemini.ensure_chapter_file_search_store(chapter)
        doc_name = gemini.add_file_to_file_search_store(
            store_name=store.file_search_store_name,
            file_name=gemini_file_name,
        )
        link = ChapterMaterialLink.objects.get(chapter=chapter, material=material)
        if doc_name:
            link.file_search_document_name = doc_name
            link.save(update_fields=["file_search_document_name"])
    except Exception as exc:  # noqa: BLE001
        material.processing_status = MaterialProcessingStatus.FAILED
        material.processing_error = str(exc)[:2000]
        material.save(update_fields=["processing_status", "processing_error", "updated_at"])
        raise

    material.processing_status = MaterialProcessingStatus.READY
    material.processing_error = ""
    material.gemini_file_name = gemini_file_name
    material.save(
        update_fields=[
            "processing_status",
            "processing_error",
            "gemini_file_name",
            "updated_at",
        ]
    )
