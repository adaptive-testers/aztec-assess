"""Question-generation API views (materials + generation)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, cast

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.courses.permissions import IsCourseStaff
from apps.quizzes.models import Chapter

from .models import ChapterMaterialLink, CourseMaterial, MaterialProcessingStatus
from .serializers import (
    ChapterMaterialCreateSerializer,
    CourseMaterialSerializer,
    QuestionGenerationRequestSerializer,
    QuestionGenerationResponseSerializer,
)
from .services import gemini, material_processing, rate_limits
from .services.storage import delete_material_file, upload_material_file

logger = logging.getLogger(__name__)


def _chapter_file_display_name_map(
    chapter: Chapter,
) -> tuple[dict[str, str], str | None]:
    """Map Gemini `documentName` / file resource strings to instructor upload filenames."""
    links = list(
        ChapterMaterialLink.objects.filter(
            chapter=chapter,
            material__processing_status=MaterialProcessingStatus.READY,
        ).select_related("material"),
    )
    single_upload: str | None = None
    if len(links) == 1:
        single_upload = links[0].material.original_filename

    file_display_names: dict[str, str] = {}
    for link in links:
        material = link.material
        orig = material.original_filename
        for raw in (
            (link.file_search_document_name or "").strip(),
            (material.gemini_file_name or "").strip(),
        ):
            if not raw:
                continue
            file_display_names[raw] = orig
            parts = raw.split("/")
            for i in range(len(parts)):
                suffix = "/".join(parts[i:])
                if suffix:
                    file_display_names.setdefault(suffix, orig)
            if raw.startswith("files/"):
                rest = raw.removeprefix("files/")
                if rest:
                    file_display_names.setdefault(rest, orig)
    return file_display_names, single_upload


def _rate_limit_response(exc: rate_limits.GeminiRateLimitExceeded) -> Response:
    body = {
        "detail": "AI request rate limit exceeded.",
        "scope": exc.scope,
        "window": exc.window,
        "limit": exc.limit,
        "retry_after": exc.retry_after_seconds,
    }
    response = Response(body, status=status.HTTP_429_TOO_MANY_REQUESTS)
    response["Retry-After"] = str(exc.retry_after_seconds)
    return response


if TYPE_CHECKING:
    from django.db.models import QuerySet
    from rest_framework.request import Request

    from apps.courses.models import Course


class ChapterMaterialListCreateView(generics.GenericAPIView):
    """List chapter-linked materials or upload/link a material for a chapter."""

    permission_classes = [IsAuthenticated, IsCourseStaff]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    serializer_class = ChapterMaterialCreateSerializer

    def get_chapter(self) -> Chapter:
        return get_object_or_404(Chapter, id=self.kwargs["chapter_id"])

    def get_course(self) -> Course:
        return cast("Course", self.get_chapter().course)

    def get_queryset(self) -> QuerySet[CourseMaterial]:
        chapter = self.get_chapter()
        return (
            CourseMaterial.objects.filter(chapter_links__chapter=chapter)
            .distinct()
            .order_by("-created_at")
        )

    def get(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        course = self.get_course()
        self.check_object_permissions(request, course)
        serializer = CourseMaterialSerializer(self.get_queryset(), many=True)
        return Response(serializer.data)

    def post(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        chapter = self.get_chapter()
        self.check_object_permissions(request, chapter.course)

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        material_id = serializer.validated_data.get("material_id")

        if material_id:
            material = get_object_or_404(
                CourseMaterial,
                id=material_id,
                course=chapter.course,
            )
            link, created = ChapterMaterialLink.objects.get_or_create(
                chapter=chapter,
                material=material,
            )
            if created and material.processing_status == MaterialProcessingStatus.READY:
                try:
                    rate_limits.enforce_gemini_rate_limit(user=request.user)
                    if not material.gemini_file_name:
                        raise RuntimeError("Linked material is missing Gemini file reference.")
                    store = gemini.ensure_chapter_file_search_store(chapter)
                    doc_name = gemini.add_file_to_file_search_store(
                        store_name=store.file_search_store_name,
                        file_name=material.gemini_file_name,
                    )
                    if doc_name:
                        link.file_search_document_name = doc_name
                        link.save(update_fields=["file_search_document_name"])
                except rate_limits.GeminiRateLimitExceeded as exc:
                    return _rate_limit_response(exc)
                except Exception:  # noqa: BLE001
                    logger.exception("Failed to index linked material for chapter %s", chapter.pk)
                    material.processing_status = MaterialProcessingStatus.FAILED
                    material.processing_error = "Failed to link material to chapter search index."
                    material.save(
                        update_fields=[
                            "processing_status",
                            "processing_error",
                            "updated_at",
                        ]
                    )
            return Response(CourseMaterialSerializer(material).data, status=status.HTTP_201_CREATED)

        upload = serializer.validated_data["file"]
        content_type = getattr(upload, "content_type", "") or "application/octet-stream"
        try:
            storage_key, size = upload_material_file(
                course_id=str(chapter.course.pk),
                file_obj=upload,
                filename=upload.name,
                content_type=content_type,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Material upload failed for chapter %s", chapter.pk)
            return Response(
                {"detail": f"Failed to upload material to storage: {exc}"},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        try:
            with transaction.atomic():
                material = CourseMaterial.objects.create(
                    course=chapter.course,
                    uploaded_by=request.user,
                    original_filename=upload.name,
                    storage_key=storage_key,
                    mime_type=content_type,
                    file_size_bytes=size,
                    processing_status=MaterialProcessingStatus.PENDING,
                )
                ChapterMaterialLink.objects.create(chapter=chapter, material=material)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Material record creation failed for chapter %s", chapter.pk)
            try:
                delete_material_file(storage_key)
            except Exception:  # noqa: BLE001
                logger.warning("Failed to clean up uploaded file %s", storage_key)
            return Response(
                {"detail": f"Failed to persist material metadata: {exc}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        try:
            rate_limits.enforce_gemini_rate_limit(user=request.user)
            material_processing.process_material_for_chapter(material=material, chapter=chapter)
        except rate_limits.GeminiRateLimitExceeded as exc:
            return _rate_limit_response(exc)
        except Exception:  # noqa: BLE001
            logger.exception("Material processing failed for material %s", material.pk)
            material.refresh_from_db()
            return Response(CourseMaterialSerializer(material).data, status=status.HTTP_201_CREATED)

        material.refresh_from_db()
        return Response(CourseMaterialSerializer(material).data, status=status.HTTP_201_CREATED)


class ChapterMaterialDeleteView(generics.DestroyAPIView):
    """Unlink a material from a chapter; delete source file if no links remain."""

    permission_classes = [IsAuthenticated, IsCourseStaff]
    serializer_class = CourseMaterialSerializer
    lookup_url_kwarg = "material_id"

    def get_chapter(self) -> Chapter:
        return get_object_or_404(Chapter, id=self.kwargs["chapter_id"])

    def get_queryset(self) -> QuerySet[CourseMaterial]:
        chapter = self.get_chapter()
        return CourseMaterial.objects.filter(chapter_links__chapter=chapter)

    def get_object(self) -> CourseMaterial:
        return get_object_or_404(
            self.get_queryset(),
            id=self.kwargs[self.lookup_url_kwarg],
        )

    def destroy(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        chapter = self.get_chapter()
        self.check_object_permissions(request, chapter.course)
        material = self.get_object()
        link = ChapterMaterialLink.objects.filter(chapter=chapter, material=material).first()
        store_name = getattr(getattr(chapter, "question_generation_index", None), "file_search_store_name", None)

        try:
            with transaction.atomic():
                if link and link.file_search_document_name:
                    try:
                        gemini.delete_document_from_file_search_store(
                            document_name=link.file_search_document_name,
                            store_name=store_name,
                        )
                    except Exception as exc:  # noqa: BLE001
                        if gemini.is_not_found_error(exc):
                            logger.info(
                                "File Search document %s already absent for material %s",
                                link.file_search_document_name,
                                material.pk,
                            )
                        else:
                            logger.warning(
                                "Failed to remove File Search document %s for material %s: %s",
                                link.file_search_document_name,
                                material.pk,
                                exc,
                            )

                ChapterMaterialLink.objects.filter(chapter=chapter, material=material).delete()
                has_links = ChapterMaterialLink.objects.filter(material=material).exists()
                if not has_links:
                    try:
                        delete_material_file(material.storage_key)
                    except Exception as exc:  # noqa: BLE001
                        raise RuntimeError(f"Failed to delete material file from storage: {exc}") from exc
                    if material.gemini_file_name:
                        try:
                            gemini.delete_uploaded_file(file_name=material.gemini_file_name)
                        except Exception:  # noqa: BLE001
                            logger.warning(
                                "Failed to delete Gemini file %s for material %s",
                                material.gemini_file_name,
                                material.pk,
                            )
                    material.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "Material delete failed for material %s in chapter %s",
                material.pk,
                chapter.pk,
            )
            return Response(
                {"detail": f"Failed to delete material: {exc}"},
                status=status.HTTP_502_BAD_GATEWAY,
            )


class ChapterQuestionGenerationView(generics.GenericAPIView):
    """Generate chapter questions from linked materials via Gemini File Search."""

    permission_classes = [IsAuthenticated, IsCourseStaff]
    serializer_class = QuestionGenerationRequestSerializer

    def post(self, request: Request, chapter_id: int) -> Response:
        chapter = get_object_or_404(Chapter, id=chapter_id)
        self.check_object_permissions(request, chapter.course)

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        if not gemini.is_gemini_configured():
            return Response(
                {"detail": "AI is not configured (GEMINI_API_KEY)."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        linked_materials = CourseMaterial.objects.filter(
            chapter_links__chapter=chapter,
            processing_status=MaterialProcessingStatus.READY,
        ).distinct()
        if not linked_materials.exists():
            return Response(
                {"detail": "No READY materials linked to this chapter."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        file_display_names, single_upload_original_name = _chapter_file_display_name_map(chapter)

        try:
            rate_limits.enforce_gemini_rate_limit(user=request.user)
            store = gemini.ensure_chapter_file_search_store(chapter)
            existing_doc_names = gemini.list_file_search_store_document_names(
                store_name=store.file_search_store_name
            )
            for material in linked_materials:
                material_processing.ensure_material_available_for_generation(
                    material=material,
                    chapter=chapter,
                    store_name=store.file_search_store_name,
                    existing_document_names=existing_doc_names,
                )
            generated_questions, citations = gemini.generate_questions_from_store(
                store_name=store.file_search_store_name,
                instructions=serializer.validated_data.get("instructions", ""),
                question_count=serializer.validated_data["question_count"],
                file_display_names=file_display_names,
                single_upload_original_name=single_upload_original_name,
            )
        except rate_limits.GeminiRateLimitExceeded as exc:
            return _rate_limit_response(exc)
        except gemini.GeminiQuestionGenerationError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except Exception:  # noqa: BLE001
            logger.exception("Unexpected question generation error for chapter %s", chapter.pk)
            return Response(
                {"detail": "Question generation failed."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        body = {
            "questions": [{**question, "citations": []} for question in generated_questions],
            "citations": citations,
        }
        output_serializer = QuestionGenerationResponseSerializer(data=body)
        output_serializer.is_valid(raise_exception=True)
        return Response(output_serializer.data, status=status.HTTP_200_OK)
