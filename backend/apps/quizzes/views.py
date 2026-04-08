from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from django.db.models import QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.courses.models import Course, CourseMembership, CourseRole
from apps.courses.permissions import user_role

from .models import (
    AttemptStatus,
    Chapter,
    Question,
    QuestionReviewStatus,
    Quiz,
    QuizAttempt,
)
from .serializers import (
    AttemptAnswerSubmitSerializer,
    AttemptDetailSerializer,
    ChapterSerializer,
    QuestionBulkImportSerializer,
    QuestionCreateUpdateSerializer,
    QuestionImportItemSerializer,
    QuestionStudentSerializer,
    QuizSerializer,
    QuizStudentSerializer,
)
from .services.attempts import submit_answer
from .services.selection import select_next_question


def is_course_staff(user: Any, course: Course) -> bool:
    role = user_role(user, course)
    return role in {CourseRole.OWNER, CourseRole.INSTRUCTOR, CourseRole.TA}


def is_course_member(user: Any, course: Course) -> bool:
    return CourseMembership.objects.filter(user=user, course=course).exists()


def _normalize_prompt(prompt: str) -> str:
    return " ".join(prompt.strip().split()).lower()


class ChapterListCreateView(generics.ListCreateAPIView):
    serializer_class = ChapterSerializer
    permission_classes = [IsAuthenticated]

    def get_course(self) -> Course:
        return get_object_or_404(Course, id=self.kwargs["course_id"])

    def get_queryset(self) -> QuerySet[Chapter]:
        course = self.get_course()
        return Chapter.objects.filter(course=course).order_by("order_index", "created_at")

    def list(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        course = self.get_course()
        if not is_course_staff(request.user, course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        return super().list(request, *_args, **_kwargs)

    def create(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        course = self.get_course()
        if not is_course_staff(request.user, course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(course=course)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class ChapterDetailView(generics.RetrieveUpdateDestroyAPIView):
    """Staff can retrieve, update, or delete a chapter. Delete cascades to questions and quizzes."""

    serializer_class = ChapterSerializer
    permission_classes = [IsAuthenticated]
    queryset = Chapter.objects.all()

    def retrieve(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        chapter = self.get_object()
        if not is_course_staff(request.user, chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        return super().retrieve(request, *_args, **_kwargs)

    def update(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        chapter = self.get_object()
        if not is_course_staff(request.user, chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        return super().update(request, *_args, **_kwargs)

    def destroy(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        chapter = self.get_object()
        if not is_course_staff(request.user, chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        return super().destroy(request, *_args, **_kwargs)


class QuestionListCreateView(generics.ListCreateAPIView):
    serializer_class = QuestionCreateUpdateSerializer
    permission_classes = [IsAuthenticated]

    def get_chapter(self) -> Chapter:
        return get_object_or_404(Chapter, id=self.kwargs["chapter_id"])

    def get_queryset(self) -> QuerySet[Question]:
        chapter = self.get_chapter()
        qs = Question.objects.filter(chapter=chapter, is_active=True).order_by("created_at")
        topic_id = self.request.query_params.get("topic")
        if topic_id:
            try:
                topic_uuid = UUID(topic_id)
            except (ValueError, AttributeError) as exc:
                raise ValidationError({"topic": ["Must be a valid UUID."]}) from exc
            try:
                qs = qs.filter(topics__id=topic_uuid).distinct()
            except DjangoValidationError as exc:  # pragma: no cover - defensive
                raise ValidationError({"topic": ["Must be a valid UUID."]}) from exc
        return qs

    def get_serializer_context(self) -> dict[str, Any]:
        context = super().get_serializer_context()
        context["chapter"] = self.get_chapter()
        return context

    def list(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        chapter = self.get_chapter()
        if not is_course_staff(request.user, chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        queryset = self.filter_queryset(self.get_queryset())
        ai_generated_count = queryset.filter(is_ai_generated=True).count()
        manual_count = queryset.filter(is_ai_generated=False).count()

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            response = self.get_paginated_response(serializer.data)
            if isinstance(response.data, dict):
                response.data["ai_generated_count"] = ai_generated_count
                response.data["manual_count"] = manual_count
            return response

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    def create(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        chapter = self.get_chapter()
        if not is_course_staff(request.user, chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(chapter=chapter, created_by=request.user)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class QuestionBulkImportView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request: Request, chapter_id: int) -> Response:
        chapter = get_object_or_404(Chapter, id=chapter_id)
        if not is_course_staff(request.user, chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)

        serializer = QuestionBulkImportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        overwrite_existing = serializer.validated_data["overwrite_existing"]
        raw_questions = serializer.validated_data["questions"]

        by_prompt = {
            _normalize_prompt(question.prompt): question
            for question in Question.objects.filter(chapter=chapter)
        }
        results: list[dict[str, Any]] = []
        summary = {
            "received": len(raw_questions),
            "created": 0,
            "updated": 0,
            "skipped": 0,
            "failed": 0,
        }

        for index, raw_item in enumerate(raw_questions):
            item_serializer = QuestionImportItemSerializer(data=raw_item)
            if not item_serializer.is_valid():
                summary["failed"] += 1
                results.append(
                    {
                        "index": index,
                        "status": "error",
                        "errors": item_serializer.errors,
                    }
                )
                continue

            item = item_serializer.validated_data
            prompt = item["prompt"].strip()
            normalized_prompt = _normalize_prompt(prompt)
            existing = by_prompt.get(normalized_prompt)

            if existing and not overwrite_existing:
                summary["skipped"] += 1
                results.append(
                    {
                        "index": index,
                        "status": "skipped",
                        "prompt": prompt,
                        "detail": "Question with same prompt already exists for chapter.",
                    }
                )
                continue

            if existing and overwrite_existing:
                existing.prompt = prompt
                existing.choices = item["choices"]
                existing.correct_index = item["correct_index"]
                existing.difficulty = item["difficulty"]
                existing.is_ai_generated = bool(item.get("is_ai_generated", False))
                existing.ai_citations = item.get("ai_citations", [])
                existing.ai_review_status = (
                    QuestionReviewStatus.PENDING_REVIEW
                    if existing.is_ai_generated
                    else QuestionReviewStatus.APPROVED
                )
                existing.is_active = True
                existing.save(
                    update_fields=[
                        "prompt",
                        "choices",
                        "correct_index",
                        "difficulty",
                        "is_ai_generated",
                        "ai_citations",
                        "ai_review_status",
                        "is_active",
                    ]
                )
                summary["updated"] += 1
                results.append(
                    {
                        "index": index,
                        "status": "updated",
                        "question_id": existing.pk,
                        "prompt": prompt,
                    }
                )
                continue

            created = Question.objects.create(
                chapter=chapter,
                prompt=prompt,
                choices=item["choices"],
                correct_index=item["correct_index"],
                difficulty=item["difficulty"],
                created_by=request.user,
                is_ai_generated=bool(item.get("is_ai_generated", False)),
                ai_citations=item.get("ai_citations", []),
                ai_review_status=(
                    QuestionReviewStatus.PENDING_REVIEW
                    if item.get("is_ai_generated", False)
                    else QuestionReviewStatus.APPROVED
                ),
            )
            by_prompt[normalized_prompt] = created
            summary["created"] += 1
            results.append(
                {
                    "index": index,
                    "status": "created",
                    "question_id": created.pk,
                    "prompt": prompt,
                }
            )

        return Response({"summary": summary, "results": results}, status=status.HTTP_200_OK)


class QuestionDetailView(generics.RetrieveUpdateDestroyAPIView):
    """Staff can retrieve/update/destroy; students get questions only via attempt flow."""

    serializer_class = QuestionCreateUpdateSerializer
    permission_classes = [IsAuthenticated]
    queryset = Question.objects.prefetch_related("topics").all()

    def retrieve(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        question = self.get_object()
        if not is_course_staff(request.user, question.chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        return super().retrieve(request, *_args, **_kwargs)

    def update(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        question = self.get_object()
        if not is_course_staff(request.user, question.chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        return super().update(request, *_args, **_kwargs)

    def destroy(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        question = self.get_object()
        if not is_course_staff(request.user, question.chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        question.is_active = False
        question.save(update_fields=["is_active"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class QuizListCreateView(generics.ListCreateAPIView):
    serializer_class = QuizSerializer
    permission_classes = [IsAuthenticated]

    def get_chapter(self) -> Chapter:
        return get_object_or_404(Chapter, id=self.kwargs["chapter_id"])

    def get_queryset(self) -> QuerySet[Quiz]:
        chapter = self.get_chapter()
        return Quiz.objects.filter(chapter=chapter).order_by("created_at")

    def list(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        chapter = self.get_chapter()
        if not is_course_staff(request.user, chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        return super().list(request, *_args, **_kwargs)

    def create(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        chapter = self.get_chapter()
        if not is_course_staff(request.user, chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(chapter=chapter)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class QuizDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = QuizSerializer
    permission_classes = [IsAuthenticated]
    queryset = Quiz.objects.all()

    def retrieve(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        quiz = self.get_object()
        if is_course_staff(request.user, quiz.chapter.course):
            return super().retrieve(request, *_args, **_kwargs)
        if not quiz.is_published or not is_course_member(request.user, quiz.chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        return super().retrieve(request, *_args, **_kwargs)

    def update(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        quiz = self.get_object()
        if not is_course_staff(request.user, quiz.chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        return super().update(request, *_args, **_kwargs)

    def destroy(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        quiz = self.get_object()
        if not is_course_staff(request.user, quiz.chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        return super().destroy(request, *_args, **_kwargs)


class StudentQuizListView(generics.ListAPIView):
    serializer_class = QuizStudentSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self) -> QuerySet[Quiz]:
        user = self.request.user
        qs = Quiz.objects.filter(
            is_published=True,
            chapter__course__memberships__user=user,
        ).distinct()
        course_id = self.request.query_params.get("course")
        chapter_id = self.request.query_params.get("chapter")
        if course_id:
            qs = qs.filter(chapter__course_id=course_id)
        if chapter_id:
            qs = qs.filter(chapter_id=chapter_id)
        return qs.order_by("created_at")


class StartAttemptView(generics.CreateAPIView):
    serializer_class = AttemptDetailSerializer
    permission_classes = [IsAuthenticated]

    def get_quiz(self) -> Quiz:
        return get_object_or_404(Quiz, id=self.kwargs["pk"], is_published=True)

    def create(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        quiz = self.get_quiz()
        if not is_course_member(request.user, quiz.chapter.course):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)

        existing = QuizAttempt.objects.filter(
            quiz=quiz,
            student=request.user,
            status=AttemptStatus.IN_PROGRESS,
        ).first()
        if existing:
            return Response(
                {"detail": "Attempt already in progress.", "attempt_id": existing.pk},
                status=status.HTTP_409_CONFLICT,
            )

        try:
            attempt = QuizAttempt.objects.create(quiz=quiz, student=request.user)
        except IntegrityError:
            return Response({"detail": "Attempt already in progress."}, status=status.HTTP_409_CONFLICT)

        first_question = select_next_question(attempt, [])
        if first_question is None:
            attempt.status = AttemptStatus.COMPLETED
            attempt.ended_at = timezone.now()
            attempt.save(update_fields=["status", "ended_at"])
            return Response(
                {
                    "attempt_id": attempt.pk,
                    "status": attempt.status,
                    "num_answered": attempt.num_answered,
                    "num_correct": attempt.num_correct,
                    "current_difficulty": attempt.current_difficulty,
                    "ended_at": attempt.ended_at,
                    "score_percent": 0.0,
                },
                status=status.HTTP_200_OK,
            )

        attempt.current_question = first_question
        attempt.save(update_fields=["current_question"])
        return Response(
            {
                "attempt_id": attempt.pk,
                "status": attempt.status,
                "num_answered": attempt.num_answered,
                "num_correct": attempt.num_correct,
                "current_difficulty": attempt.current_difficulty,
                "question": QuestionStudentSerializer(first_question).data,
            },
            status=status.HTTP_201_CREATED,
        )


class SubmitAnswerView(generics.CreateAPIView):
    serializer_class = AttemptAnswerSubmitSerializer
    permission_classes = [IsAuthenticated]

    def get_attempt(self) -> QuizAttempt:
        return get_object_or_404(QuizAttempt, id=self.kwargs["pk"])

    def create(self, request: Request, *_args: Any, **_kwargs: Any) -> Response:
        attempt = self.get_attempt()
        if attempt.student != request.user:
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = submit_answer(
            attempt=attempt,
            question_id=serializer.validated_data["question_id"],
            selected_index=serializer.validated_data["selected_index"],
        )
        if "error" in result:
            return Response({"detail": result["error"]}, status=result.get("status_code", 400))

        attempt = result["attempt"]
        payload = {
            "attempt_id": attempt.pk,
            "is_correct": result["is_correct"],
            "num_answered": attempt.num_answered,
            "num_correct": attempt.num_correct,
            "current_difficulty": attempt.current_difficulty,
            "status": attempt.status,
        }

        if result.get("completed"):
            payload["ended_at"] = attempt.ended_at
            payload["score_percent"] = (
                round(100.0 * attempt.num_correct / attempt.num_answered, 2)
                if attempt.num_answered
                else 0.0
            )
            return Response(payload, status=status.HTTP_200_OK)

        payload["next_question"] = QuestionStudentSerializer(result["next_question"]).data
        return Response(payload, status=status.HTTP_200_OK)


class AttemptDetailView(generics.RetrieveAPIView):
    serializer_class = AttemptDetailSerializer
    permission_classes = [IsAuthenticated]
    queryset = QuizAttempt.objects.all()

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        attempt = self.get_object()
        if attempt.student != request.user:
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        return super().retrieve(request, *args, **kwargs)
