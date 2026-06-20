from __future__ import annotations

import json
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.question_generation.models import ChapterFileSearchIndex, ChapterMaterialLink
from apps.question_generation.services import gemini
from apps.quizzes.models import Chapter


class Command(BaseCommand):
    help = "Inspect a chapter's question-generation store and compare Gemini documents to linked materials."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--chapter-id",
            type=int,
            required=True,
            help="Chapter ID to inspect.",
        )
        parser.add_argument(
            "--prune-unexpected",
            action="store_true",
            help="Delete Gemini store documents that are not linked to the chapter anymore.",
        )

    def handle(self, *_args: Any, **options: Any) -> None:
        chapter_id = options["chapter_id"]
        prune_unexpected = bool(options["prune_unexpected"])

        try:
            chapter = Chapter.objects.select_related("course").get(id=chapter_id)
        except Chapter.DoesNotExist as exc:
            raise CommandError(f"Chapter {chapter_id} does not exist.") from exc

        try:
            store = ChapterFileSearchIndex.objects.get(chapter=chapter)
        except ChapterFileSearchIndex.DoesNotExist as exc:
            raise CommandError(
                f"Chapter {chapter_id} does not have a question-generation store."
            ) from exc

        links = list(
            ChapterMaterialLink.objects.filter(chapter=chapter)
            .select_related("material")
            .order_by("created_at")
        )
        gemini_documents = gemini.list_file_search_store_documents(
            store_name=store.file_search_store_name
        )

        linked_doc_names = {
            gemini.normalize_document_name(link.file_search_document_name)
            for link in links
            if link.file_search_document_name.strip()
        }
        store_documents_by_short_name = {
            gemini.normalize_document_name(str(doc.get("name", "")).strip()): str(doc.get("name", "")).strip()
            for doc in gemini_documents
            if str(doc.get("name", "")).strip()
        }
        store_doc_names = set(store_documents_by_short_name)

        unexpected_doc_names = sorted(name for name in store_doc_names if name not in linked_doc_names)
        missing_doc_names = sorted(name for name in linked_doc_names if name not in store_doc_names)

        self.stdout.write(
            f"Chapter {chapter.pk} ({chapter.title})\n"
            f"Course: {chapter.course.pk} ({chapter.course.title})\n"
            f"Store: {store.file_search_store_name}"
        )
        self.stdout.write("")
        self.stdout.write("Linked materials:")
        if not links:
            self.stdout.write("  (none)")
        for link in links:
            material = link.material
            self.stdout.write(
                "  "
                f"material_id={material.id} "
                f"status={material.processing_status} "
                f"filename={material.original_filename!r} "
                f"gemini_file={material.gemini_file_name or '-'} "
                f"linked_document={link.file_search_document_name or '-'}"
            )

        self.stdout.write("")
        self.stdout.write("Gemini store documents:")
        if not gemini_documents:
            self.stdout.write("  (none)")
        for document in gemini_documents:
            raw_name = str(document.get("name", "")).strip()
            normalized_name = gemini.normalize_document_name(raw_name)
            payload = json.dumps(document, sort_keys=True, default=str)
            self.stdout.write(f"  name={normalized_name or raw_name or '-'} payload={payload}")

        self.stdout.write("")
        self.stdout.write(
            f"Unexpected store documents (present in Gemini, not linked locally): {len(unexpected_doc_names)}"
        )
        for name in unexpected_doc_names:
            self.stdout.write(f"  {name}")

        self.stdout.write("")
        self.stdout.write(
            f"Missing linked documents (linked locally, absent in Gemini): {len(missing_doc_names)}"
        )
        for name in missing_doc_names:
            self.stdout.write(f"  {name}")

        if prune_unexpected and unexpected_doc_names:
            self.stdout.write("")
            self.stdout.write("Pruning unexpected Gemini store documents...")
            for name in unexpected_doc_names:
                raw_name = store_documents_by_short_name[name]
                gemini.delete_document_from_file_search_store(document_name=raw_name)
                self.stdout.write(f"  deleted {name}")
