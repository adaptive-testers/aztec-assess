from __future__ import annotations

from typing import Any
from unittest.mock import patch

from django.test import TestCase

from apps.question_generation.models import (
    ChapterMaterialLink,
    CourseMaterial,
    MaterialProcessingStatus,
)
from apps.question_generation.services import material_processing
from apps.quizzes.tests.test_utils import make_course_and_chapter


class EnsureMaterialAvailableForGenerationTests(TestCase):
    def setUp(self) -> None:
        self.course, self.chapter = make_course_and_chapter()
        self.owner = self.course.owner
        self.material = CourseMaterial.objects.create(
            course=self.course,
            uploaded_by=self.owner,
            original_filename="notes.txt",
            storage_key="question_generation_materials/course/notes.txt",
            mime_type="text/plain",
            file_size_bytes=12,
            processing_status=MaterialProcessingStatus.READY,
            gemini_file_name="files/existing-1",
        )
        self.link = ChapterMaterialLink.objects.create(
            chapter=self.chapter,
            material=self.material,
            file_search_document_name="fileSearchStores/store-1/documents/doc-1",
        )

    @patch("apps.question_generation.services.material_processing.gemini.get_uploaded_file")
    @patch("apps.question_generation.services.material_processing.gemini.add_file_to_file_search_store")
    def test_reimports_when_store_document_missing(
        self,
        import_mock: Any,
        get_file_mock: Any,
    ) -> None:
        get_file_mock.return_value = object()
        import_mock.return_value = "fileSearchStores/store-1/documents/doc-2"
        existing_document_names = set()

        document_name = material_processing.ensure_material_available_for_generation(
            material=self.material,
            chapter=self.chapter,
            store_name="fileSearchStores/store-1",
            existing_document_names=existing_document_names,
        )

        self.assertEqual(document_name, "fileSearchStores/store-1/documents/doc-2")
        self.link.refresh_from_db()
        self.assertEqual(self.link.file_search_document_name, document_name)
        get_file_mock.assert_called_once_with(file_name="files/existing-1")
        import_mock.assert_called_once_with(
            store_name="fileSearchStores/store-1",
            file_name="files/existing-1",
        )

    @patch("apps.question_generation.services.material_processing.storage.read_material_file")
    @patch("apps.question_generation.services.material_processing.gemini.upload_file_to_gemini")
    @patch("apps.question_generation.services.material_processing.gemini.is_not_found_error")
    @patch("apps.question_generation.services.material_processing.gemini.get_uploaded_file")
    @patch("apps.question_generation.services.material_processing.gemini.add_file_to_file_search_store")
    def test_reuploads_when_gemini_file_missing(
        self,
        import_mock: Any,
        get_file_mock: Any,
        not_found_mock: Any,
        upload_mock: Any,
        read_mock: Any,
    ) -> None:
        get_file_mock.side_effect = RuntimeError("404 NOT_FOUND")
        not_found_mock.return_value = True
        read_mock.return_value = b"chapter notes"
        upload_mock.return_value = "files/reuploaded-1"
        import_mock.return_value = "fileSearchStores/store-1/documents/doc-3"

        document_name = material_processing.ensure_material_available_for_generation(
            material=self.material,
            chapter=self.chapter,
            store_name="fileSearchStores/store-1",
            existing_document_names=set(),
        )

        self.assertEqual(document_name, "fileSearchStores/store-1/documents/doc-3")
        self.material.refresh_from_db()
        self.link.refresh_from_db()
        self.assertEqual(self.material.gemini_file_name, "files/reuploaded-1")
        self.assertEqual(self.link.file_search_document_name, document_name)
        read_mock.assert_called_once_with(self.material.storage_key)
        upload_mock.assert_called_once_with(
            file_bytes=b"chapter notes",
            mime_type="text/plain",
            display_name="notes.txt",
        )
