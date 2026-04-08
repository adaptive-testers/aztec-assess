from django.urls import path

from .views import (
    ChapterMaterialDeleteView,
    ChapterMaterialListCreateView,
    ChapterQuestionGenerationView,
)

urlpatterns = [
    path(
        "chapters/<int:chapter_id>/question-generation/materials/",
        ChapterMaterialListCreateView.as_view(),
        name="question-generation-material-list-create",
    ),
    path(
        "chapters/<int:chapter_id>/question-generation/materials/<uuid:material_id>/",
        ChapterMaterialDeleteView.as_view(),
        name="question-generation-material-delete",
    ),
    path(
        "chapters/<int:chapter_id>/question-generation/generate/",
        ChapterQuestionGenerationView.as_view(),
        name="question-generation-generate",
    ),
]
