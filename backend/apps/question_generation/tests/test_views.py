from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from apps.courses.models import CourseMembership, CourseRole
from apps.question_generation.models import (
    ChapterMaterialLink,
    CourseMaterial,
    MaterialProcessingStatus,
)
from apps.quizzes.models import Chapter
from apps.quizzes.tests.test_utils import make_course_and_chapter

User = get_user_model()


class ChapterMaterialViewsTests(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.course, self.chapter = make_course_and_chapter()
        self.owner = self.course.owner
        self.student = User.objects.create_user(email="student@example.com", password="pass123")
        CourseMembership.objects.create(
            course=self.course,
            user=self.owner,
            role=CourseRole.OWNER,
        )
        CourseMembership.objects.create(
            course=self.course,
            user=self.student,
            role=CourseRole.STUDENT,
        )

    def _materials_url(self, chapter: Chapter | None = None) -> str:
        target = chapter or self.chapter
        return reverse(
            "question-generation-material-list-create",
            kwargs={"chapter_id": target.id},
        )

    def _generate_url(self, chapter: Chapter | None = None) -> str:
        target = chapter or self.chapter
        return reverse(
            "question-generation-generate",
            kwargs={"chapter_id": target.id},
        )

    def _material_detail_url(self, material_id: str, chapter: Chapter | None = None) -> str:
        target = chapter or self.chapter
        return reverse(
            "question-generation-material-delete",
            kwargs={"chapter_id": target.id, "material_id": material_id},
        )

    def test_list_materials_requires_staff(self) -> None:
        self.client.force_authenticate(user=self.student)
        res = self.client.get(self._materials_url())
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    @patch("apps.question_generation.views.material_processing.process_material_for_chapter")
    @patch("apps.question_generation.views.upload_material_file")
    def test_upload_material_creates_linked_material(
        self,
        upload_mock: Any,
        process_mock: Any,
    ) -> None:
        self.client.force_authenticate(user=self.owner)
        upload_mock.return_value = ("question_generation_materials/course/file.txt", 10)

        def _mark_ready(*, material: CourseMaterial, chapter: Chapter) -> None:
            _ = chapter
            material.processing_status = MaterialProcessingStatus.READY
            material.save(update_fields=["processing_status"])

        process_mock.side_effect = _mark_ready

        payload_file = SimpleUploadedFile("notes.txt", b"hello world", content_type="text/plain")
        res = self.client.post(
            self._materials_url(),
            data={"file": payload_file},
            format="multipart",
        )

        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        material_id = res.data["id"]
        material = CourseMaterial.objects.get(id=material_id)
        self.assertEqual(material.course_id, self.course.id)
        self.assertEqual(material.processing_status, MaterialProcessingStatus.READY)
        self.assertTrue(
            ChapterMaterialLink.objects.filter(chapter=self.chapter, material=material).exists()
        )

    @patch("apps.question_generation.views.upload_material_file")
    def test_upload_material_returns_structured_error_when_storage_fails(
        self,
        upload_mock: Any,
    ) -> None:
        self.client.force_authenticate(user=self.owner)
        upload_mock.side_effect = RuntimeError("storage unavailable")

        payload_file = SimpleUploadedFile("notes.txt", b"hello world", content_type="text/plain")
        res = self.client.post(
            self._materials_url(),
            data={"file": payload_file},
            format="multipart",
        )

        self.assertEqual(res.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertIn("Failed to upload material to storage", res.data["detail"])

    @patch("apps.question_generation.views.gemini.generate_questions_from_store")
    @patch("apps.question_generation.views.gemini.ensure_chapter_file_search_store")
    @patch("apps.question_generation.views.gemini.is_gemini_configured")
    def test_generate_questions_returns_candidates(
        self,
        configured_mock: Any,
        ensure_store_mock: Any,
        generate_mock: Any,
    ) -> None:
        self.client.force_authenticate(user=self.owner)
        configured_mock.return_value = True
        ensure_store_mock.return_value = SimpleNamespace(file_search_store_name="file-search-stores/abc")
        generate_mock.return_value = (
            [
                {
                    "prompt": "What is Python primarily used for?",
                    "choices": ["Baking", "Programming", "Sports", "Music"],
                    "correct_index": 1,
                    "difficulty": "EASY",
                }
            ],
            [{"title": "Lecture Notes 1", "uri": "", "source": "material"}],
        )
        material = CourseMaterial.objects.create(
            course=self.course,
            uploaded_by=self.owner,
            original_filename="notes.txt",
            storage_key="question_generation_materials/course/notes.txt",
            mime_type="text/plain",
            file_size_bytes=12,
            processing_status=MaterialProcessingStatus.READY,
            gemini_file_name="files/abc123",
        )
        ChapterMaterialLink.objects.create(chapter=self.chapter, material=material)

        res = self.client.post(
            self._generate_url(),
            data={
                "instructions": "Create one foundational question",
                "question_count": 1,
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res.data["questions"]), 1)
        self.assertEqual(res.data["questions"][0]["difficulty"], "EASY")
        self.assertEqual(res.data["citations"][0]["title"], "Lecture Notes 1")

    @patch("apps.question_generation.views.gemini.is_gemini_configured")
    def test_generate_questions_returns_503_when_gemini_missing(
        self,
        configured_mock: Any,
    ) -> None:
        self.client.force_authenticate(user=self.owner)
        configured_mock.return_value = False
        res = self.client.post(
            self._generate_url(),
            data={"instructions": "Create one question"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

    @patch("apps.question_generation.views.gemini.generate_questions_from_store")
    @patch("apps.question_generation.views.gemini.ensure_chapter_file_search_store")
    @patch("apps.question_generation.views.gemini.is_gemini_configured")
    def test_generate_questions_returns_structured_error_on_generation_failure(
        self,
        configured_mock: Any,
        ensure_store_mock: Any,
        generate_mock: Any,
    ) -> None:
        self.client.force_authenticate(user=self.owner)
        configured_mock.return_value = True
        ensure_store_mock.return_value = SimpleNamespace(file_search_store_name="file-search-stores/abc")
        generate_mock.side_effect = RuntimeError("generation timeout")

        material = CourseMaterial.objects.create(
            course=self.course,
            uploaded_by=self.owner,
            original_filename="notes.txt",
            storage_key="question_generation_materials/course/notes.txt",
            mime_type="text/plain",
            file_size_bytes=12,
            processing_status=MaterialProcessingStatus.READY,
            gemini_file_name="files/abc123",
        )
        ChapterMaterialLink.objects.create(chapter=self.chapter, material=material)

        res = self.client.post(
            self._generate_url(),
            data={
                "instructions": "Create one foundational question",
                "question_count": 1,
            },
            format="json",
        )

        self.assertEqual(res.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertIn("Question generation failed", res.data["detail"])

    @patch("apps.question_generation.views.delete_material_file")
    def test_delete_material_returns_structured_error_when_storage_delete_fails(
        self,
        delete_mock: Any,
    ) -> None:
        self.client.force_authenticate(user=self.owner)
        delete_mock.side_effect = RuntimeError("gcs delete failed")
        material = CourseMaterial.objects.create(
            course=self.course,
            uploaded_by=self.owner,
            original_filename="notes.txt",
            storage_key="question_generation_materials/course/notes.txt",
            mime_type="text/plain",
            file_size_bytes=12,
            processing_status=MaterialProcessingStatus.FAILED,
        )
        ChapterMaterialLink.objects.create(chapter=self.chapter, material=material)

        res = self.client.delete(self._material_detail_url(str(material.id)))

        self.assertEqual(res.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertIn("Failed to delete material", res.data["detail"])
        self.assertTrue(CourseMaterial.objects.filter(id=material.id).exists())
