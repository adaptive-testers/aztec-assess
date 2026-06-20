"""Gemini File Search + generation client helpers."""

from __future__ import annotations

import io
import re
import time
from typing import TYPE_CHECKING, Any, Literal, cast

from django.conf import settings
from pydantic import BaseModel, Field, TypeAdapter, ValidationError, field_validator

from apps.question_generation.models import ChapterFileSearchIndex

if TYPE_CHECKING:
    from apps.quizzes.models import Chapter


class GeminiQuestionGenerationError(RuntimeError):
    """Raised when Gemini calls fail for question-generation operations."""


class GeneratedQuestionItem(BaseModel):
    prompt: str = Field(
        description=(
            "Assessment question stem about facts from the retrieved course materials only."
        ),
    )
    choices: list[str] = Field(
        min_length=4,
        max_length=4,
        description="Exactly four answer options; one matches the material, others are plausible distractors.",
    )
    correct_index: int = Field(ge=0, le=3)
    difficulty: Literal["EASY", "MEDIUM", "HARD"]

    @field_validator("prompt")
    @classmethod
    def _validate_prompt(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("prompt must not be empty")
        return cleaned

    @field_validator("choices")
    @classmethod
    def _validate_choices(cls, value: list[str]) -> list[str]:
        cleaned = [choice.strip() for choice in value]
        if len(cleaned) != 4:
            raise ValueError("choices must contain exactly 4 options")
        if any(not choice for choice in cleaned):
            raise ValueError("choices must not contain blank strings")
        return cleaned


QUESTION_LIST_ADAPTER = TypeAdapter(list[GeneratedQuestionItem])


def is_gemini_configured() -> bool:
    return bool(getattr(settings, "GEMINI_API_KEY", ""))


def is_not_found_error(exc: Exception) -> bool:
    """Best-effort detection for provider/resource-not-found errors."""
    for attr in ("status_code", "code"):
        if getattr(exc, attr, None) == 404:
            return True

    provider_status = str(getattr(exc, "status", "") or "").upper()
    if provider_status == "NOT_FOUND":
        return True

    details = str(getattr(exc, "details", "") or "")
    message = str(getattr(exc, "message", "") or "")
    haystack = f"{exc} {details} {message}".lower()
    return (
        "404" in haystack
        and (
            "not found" in haystack
            or "not_found" in haystack
            or "does not exist" in haystack
        )
    )


def _get_client() -> Any:
    api_key = getattr(settings, "GEMINI_API_KEY", "") or ""
    if not api_key:
        raise GeminiQuestionGenerationError("GEMINI_API_KEY is not configured.")

    from google import genai

    return genai.Client(api_key=api_key)


def _get_types_module() -> Any:
    from google.genai import types

    return types


def _to_plain(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, dict):
        return {k: _to_plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_plain(v) for v in value]
    if hasattr(value, "model_dump"):
        return _to_plain(value.model_dump())
    if hasattr(value, "to_dict"):
        return _to_plain(value.to_dict())
    if hasattr(value, "__dict__"):
        return _to_plain(vars(value))
    return value


def normalize_document_name(document_name: str) -> str:
    name = document_name.strip()
    if not name:
        return ""
    marker = "/documents/"
    if marker in name:
        return name.split(marker, maxsplit=1)[1].strip()
    return name.rsplit("/", maxsplit=1)[-1].strip()


_CITATION_SNIPPET_MAX = 6000
_CITATION_MERGED_SNIPPET_MAX = 14000
_IMPORT_FILE_POLL_INTERVAL_SECONDS = 5.0
_IMPORT_FILE_TIMEOUT_SECONDS = 120.0
_META_PATTERN = re.compile(
    r"(?i)\b("
    r"system prompt|developer prompt|prompt injection|ignore (previous|prior) instructions|"
    r"json schema|response schema|as an ai|as a language model|"
    r"provided (materials|text|documents)|course materials state|according to (the )?(materials|text)"
    r")\b"
)


def _truncate_snippet(text: str, *, max_len: int = _CITATION_SNIPPET_MAX) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


def _display_name_from_document_name(document_name: str) -> str:
    name = normalize_document_name(document_name)
    if not name:
        return ""
    return name


def _lookup_uploaded_original_filename(
    document_name: str,
    file_display_names: dict[str, str] | None,
) -> str | None:
    """Map Gemini file resource name to instructor upload filename when possible."""
    if not document_name or not file_display_names:
        return None
    dn = normalize_document_name(document_name)
    if dn in file_display_names:
        return file_display_names[dn]
    tail = normalize_document_name(dn)
    candidate_keys = {dn, f"files/{tail}", tail}
    for key in candidate_keys:
        if key in file_display_names:
            return file_display_names[key]
    for gemini_name, original in file_display_names.items():
        g_tail = gemini_name.rsplit("/", maxsplit=1)[-1]
        if gemini_name.endswith(tail) or gemini_name.endswith(dn) or dn.endswith(g_tail):
            return original
        if tail and tail == g_tail:
            return original
    return None


def _citation_merge_group_key(
    entry: dict[str, str],
    file_display_names: dict[str, str] | None,
) -> tuple[str, str]:
    """Stable grouping so variants of the same uploaded file merge into one citation row."""
    document_name = (entry.get("document_name") or "").strip()
    if document_name:
        upload = _lookup_uploaded_original_filename(document_name, file_display_names)
        if upload:
            return ("upload", upload)
        tail = document_name.rsplit("/", maxsplit=1)[-1]
        if tail:
            return ("doc_tail", tail)
    uri = (entry.get("uri") or "").strip()
    if uri:
        return ("uri", uri)
    title = (entry.get("title") or "").strip()
    return ("title", title or "unknown")


def _page_label_from_rag_chunk(rag: dict[str, Any]) -> str:
    page_span = rag.get("pageSpan") or rag.get("page_span")
    if not isinstance(page_span, dict):
        return ""
    first = page_span.get("firstPage")
    if first is None:
        first = page_span.get("first_page")
    last = page_span.get("lastPage")
    if last is None:
        last = page_span.get("last_page")
    try:
        fp = int(first) if first is not None else None
        lp = int(last) if last is not None else None
    except (TypeError, ValueError):
        return ""
    if fp is None:
        return ""
    if lp is None or lp == fp:
        return f"p. {fp}"
    return f"pp. {fp}–{lp}"


def _citation_from_retrieved_context(
    *,
    web: dict[str, Any] | None,
    retrieved_context: dict[str, Any] | None,
    file_display_names: dict[str, str] | None,
    single_material_display_name: str | None = None,
) -> dict[str, str] | None:
    if isinstance(web, dict) and web:
        w_title = web.get("title")
        w_uri = web.get("uri")
        title = w_title if isinstance(w_title, str) and w_title.strip() else "Web"
        uri = w_uri if isinstance(w_uri, str) else ""
        return {
            "title": title.strip(),
            "uri": uri,
            "source": "web",
            "document_name": "",
            "snippet": "",
            "page_label": "",
        }

    if not isinstance(retrieved_context, dict):
        return None

    doc_name_raw = retrieved_context.get("documentName")
    if doc_name_raw is None:
        doc_name_raw = retrieved_context.get("document_name")
    document_name = doc_name_raw.strip() if isinstance(doc_name_raw, str) else ""

    ctx_title = retrieved_context.get("title")
    title_str = ctx_title.strip() if isinstance(ctx_title, str) and ctx_title.strip() else ""

    uri_raw = retrieved_context.get("uri")
    uri = uri_raw.strip() if isinstance(uri_raw, str) else ""

    text_raw = retrieved_context.get("text")
    snippet = ""
    if isinstance(text_raw, str) and text_raw.strip():
        snippet = _truncate_snippet(text_raw)

    page_label = ""
    rag = retrieved_context.get("ragChunk") or retrieved_context.get("rag_chunk")
    if isinstance(rag, dict):
        page_label = _page_label_from_rag_chunk(rag)
        if not snippet:
            rag_text = rag.get("text")
            if isinstance(rag_text, str) and rag_text.strip():
                snippet = _truncate_snippet(rag_text)

    upload_label = _lookup_uploaded_original_filename(document_name, file_display_names)
    if not upload_label and single_material_display_name:
        upload_label = single_material_display_name
    # API `title` is often a heading inside the file, not the upload name — prefer upload_label.
    display_title = (
        upload_label
        or _display_name_from_document_name(document_name)
        or title_str
        or "Material"
    )

    return {
        "title": display_title,
        "uri": uri,
        "source": "material",
        "document_name": document_name,
        "snippet": snippet,
        "page_label": page_label,
    }


def _citation_dedupe_key(entry: dict[str, str]) -> tuple[str, str, str]:
    return (
        entry.get("document_name", "") or entry.get("uri", "") or entry.get("title", ""),
        entry.get("page_label", ""),
        (entry.get("snippet", "") or "")[:80],
    )


def _extract_response_text(response: Any) -> str:
    text = getattr(response, "text", None)
    if isinstance(text, str) and text.strip():
        return text.strip()

    payload = cast("dict[str, Any]", _to_plain(response) or {})
    candidates = payload.get("candidates")
    if isinstance(candidates, list):
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            content = candidate.get("content")
            if not isinstance(content, dict):
                continue
            parts = content.get("parts")
            if not isinstance(parts, list):
                continue
            buffer: list[str] = []
            for part in parts:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    buffer.append(part["text"])
            if buffer:
                return "\n".join(buffer).strip()
    return ""


def upload_file_to_gemini(
    *,
    file_bytes: bytes,
    mime_type: str,
    display_name: str,
) -> str:
    client = _get_client()
    buffer = io.BytesIO(file_bytes)
    buffer.name = display_name
    config = {
        "mime_type": mime_type or "application/octet-stream",
        "display_name": display_name,
    }
    uploaded = client.files.upload(file=buffer, config=config)
    uploaded_name = getattr(uploaded, "name", None)
    if not isinstance(uploaded_name, str) or not uploaded_name:
        raise GeminiQuestionGenerationError("Gemini upload did not return a file name.")
    return uploaded_name


def ensure_chapter_file_search_store(chapter: Chapter) -> ChapterFileSearchIndex:
    existing = ChapterFileSearchIndex.objects.filter(chapter=chapter).first()
    if existing:
        return existing

    client = _get_client()
    display_name = f"chapter-{chapter.pk}-question-generation"
    created = client.file_search_stores.create(config={"display_name": display_name})
    store_name = getattr(created, "name", None)
    if not isinstance(store_name, str) or not store_name:
        raise GeminiQuestionGenerationError("Could not create file search store.")
    return ChapterFileSearchIndex.objects.create(
        chapter=chapter,
        file_search_store_name=store_name,
    )


def _import_file_operation_document_name(operation: Any) -> str | None:
    """Parse document_name from a completed import_file long-running operation."""
    response = getattr(operation, "response", None)
    if response is not None:
        name = getattr(response, "document_name", None)
        if isinstance(name, str) and name.strip():
            return name.strip()
    payload = cast("dict[str, Any]", _to_plain(operation) or {})
    resp = payload.get("response")
    if isinstance(resp, dict):
        for key in ("documentName", "document_name"):
            val = resp.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def add_file_to_file_search_store(*, store_name: str, file_name: str) -> str | None:
    """Import a Files API object into a store. Returns store document resource name if present."""
    client = _get_client()
    operation = client.file_search_stores.import_file(
        file_search_store_name=store_name,
        file_name=file_name,
    )
    deadline = time.monotonic() + _IMPORT_FILE_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        done = bool(getattr(operation, "done", False))
        if done:
            break
        time.sleep(_IMPORT_FILE_POLL_INTERVAL_SECONDS)
        try:
            operation = client.operations.get(operation=operation)
        except TypeError:
            operation = client.operations.get(operation)
    else:
        raise GeminiQuestionGenerationError(
            "Timed out while preparing the material for generation. Please try again."
        )

    operation_payload = cast("dict[str, Any]", _to_plain(operation) or {})
    if operation_payload.get("error"):
        raise GeminiQuestionGenerationError(
            f"File Search indexing failed: {operation_payload['error']}"
        )
    return _import_file_operation_document_name(operation)


def delete_document_from_file_search_store(*, document_name: str, store_name: str | None = None) -> None:
    """Delete a File Search store document and its chunks."""
    raw_name = document_name.strip()
    if not raw_name:
        return
    if "/documents/" in raw_name:
        delete_name = raw_name
    else:
        short_name = normalize_document_name(raw_name)
        if not short_name:
            return
        if not store_name:
            raise GeminiQuestionGenerationError(
                "File Search store name is required when deleting by short document name."
            )
        delete_name = f"{store_name.rstrip('/')}/documents/{short_name}"
    client = _get_client()
    client.file_search_stores.documents.delete(
        name=delete_name,
        config={"force": True},
    )


def delete_uploaded_file(*, file_name: str) -> None:
    """Delete a file from the Files API."""
    if not file_name.strip():
        return
    client = _get_client()
    client.files.delete(name=file_name)


def get_uploaded_file(*, file_name: str) -> Any:
    """Fetch a file from the Files API."""
    if not file_name.strip():
        raise GeminiQuestionGenerationError("Gemini file name is required.")
    client = _get_client()
    return client.files.get(name=file_name)


def list_file_search_store_document_names(*, store_name: str) -> set[str]:
    """Return all document resource names currently present in a File Search store."""
    client = _get_client()
    names: set[str] = set()
    pager = client.file_search_stores.documents.list(parent=store_name)
    for document in pager:
        name = getattr(document, "name", None)
        if isinstance(name, str) and name.strip():
            names.add(normalize_document_name(name))
    return names


def list_file_search_store_documents(*, store_name: str) -> list[dict[str, Any]]:
    """Return plain document payloads currently present in a File Search store."""
    client = _get_client()
    documents: list[dict[str, Any]] = []
    pager = client.file_search_stores.documents.list(parent=store_name)
    for document in pager:
        payload = cast("dict[str, Any]", _to_plain(document) or {})
        if payload:
            documents.append(payload)
    return documents


def prune_file_search_store_documents(
    *,
    store_name: str,
    allowed_document_names: set[str],
) -> None:
    """Delete store documents that are not in the allowed set."""
    if not allowed_document_names:
        return
    client = _get_client()
    for name in list_file_search_store_document_names(store_name=store_name):
        if name not in allowed_document_names:
            client.file_search_stores.documents.delete(
                name=name,
                config={"force": True},
            )


def _validate_structured_questions(response: Any, *, expected_count: int) -> list[dict[str, Any]]:
    parsed_payload = getattr(response, "parsed", None)
    try:
        if parsed_payload is not None:
            validated_items = QUESTION_LIST_ADAPTER.validate_python(parsed_payload)
        else:
            text = _extract_response_text(response)
            if not text:
                raise GeminiQuestionGenerationError(
                    "Gemini returned empty JSON normalization output."
                )
            validated_items = QUESTION_LIST_ADAPTER.validate_json(text)
    except ValidationError as exc:
        raise GeminiQuestionGenerationError(
            "Gemini returned JSON that did not match the required question schema."
        ) from exc

    if len(validated_items) != expected_count:
        raise GeminiQuestionGenerationError(
            f"Expected {expected_count} questions, received {len(validated_items)}."
        )

    return [item.model_dump() for item in validated_items]


def _assert_generated_content_is_safe(items: list[dict[str, Any]]) -> None:
    for index, item in enumerate(items):
        prompt = str(item.get("prompt", "")).strip()
        if _META_PATTERN.search(prompt):
            raise GeminiQuestionGenerationError(
                f"Generated question {index + 1} failed safety checks. Try revising instructions."
            )
        raw_choices = item.get("choices", [])
        if not isinstance(raw_choices, list):
            continue
        for choice in raw_choices:
            if _META_PATTERN.search(str(choice)):
                raise GeminiQuestionGenerationError(
                    f"Generated question {index + 1} failed safety checks. Try revising instructions."
                )


def _merge_citations_by_source(
    entries: list[dict[str, str]],
    *,
    file_display_names: dict[str, str] | None = None,
    max_snippets: int = 8,
    merged_snippet_max: int = _CITATION_MERGED_SNIPPET_MAX,
) -> list[dict[str, str]]:
    """One row per source document/URI; merge excerpt snippets to reduce UI noise."""
    groups: dict[tuple[str, str], list[dict[str, str]]] = {}
    order: list[tuple[str, str]] = []
    for entry in entries:
        key = _citation_merge_group_key(entry, file_display_names)
        if key not in groups:
            order.append(key)
            groups[key] = []
        groups[key].append(entry)

    merged: list[dict[str, str]] = []
    for key in order:
        group = groups[key]
        base = dict(group[0])
        upload_title: str | None = None
        for item in group:
            dn = (item.get("document_name") or "").strip()
            found = _lookup_uploaded_original_filename(dn, file_display_names)
            if found:
                upload_title = found
                break
        if upload_title:
            base["title"] = upload_title

        snippets: list[str] = []
        for item in group:
            s = (item.get("snippet") or "").strip()
            if s and s not in snippets:
                snippets.append(s)
            if len(snippets) >= max_snippets:
                break
        combined = "\n\n".join(snippets)
        if len(combined) > merged_snippet_max:
            combined = combined[: merged_snippet_max - 1].rstrip() + "…"
        base["snippet"] = combined
        page_labels = [g.get("page_label", "") for g in group if g.get("page_label")]
        base["page_label"] = page_labels[0] if len(set(page_labels)) == 1 else ""
        merged.append(base)
    return merged


def _extract_citations(
    response: Any,
    *,
    file_display_names: dict[str, str] | None = None,
    single_material_display_name: str | None = None,
) -> list[dict[str, str]]:
    payload = cast("dict[str, Any]", _to_plain(response) or {})
    candidates = payload.get("candidates")
    if not isinstance(candidates, list):
        return []

    citations: list[dict[str, str]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        grounding = candidate.get("groundingMetadata")
        if not isinstance(grounding, dict):
            grounding = candidate.get("grounding_metadata")
        if not isinstance(grounding, dict):
            continue
        chunks = grounding.get("groundingChunks")
        if not isinstance(chunks, list):
            chunks = grounding.get("grounding_chunks")
        if not isinstance(chunks, list):
            continue
        for chunk in chunks:
            if not isinstance(chunk, dict):
                continue
            web = chunk.get("web")
            if not isinstance(web, dict):
                web = None
            retrieved_context = chunk.get("retrievedContext")
            if not isinstance(retrieved_context, dict):
                retrieved_context = chunk.get("retrieved_context")
            if not isinstance(retrieved_context, dict):
                retrieved_context = None

            entry = _citation_from_retrieved_context(
                web=web,
                retrieved_context=retrieved_context,
                file_display_names=file_display_names,
                single_material_display_name=single_material_display_name,
            )
            if entry is None:
                continue
            dedupe_key = _citation_dedupe_key(entry)
            if dedupe_key in seen_keys:
                continue
            seen_keys.add(dedupe_key)
            citations.append(entry)
    return citations


def generate_questions_from_store(
    *,
    store_name: str,
    instructions: str,
    question_count: int,
    file_display_names: dict[str, str] | None = None,
    single_upload_original_name: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    client = _get_client()
    types = _get_types_module()

    generation_model = getattr(
        settings,
        "GEMINI_QUESTION_GENERATION_MODEL",
        "gemini-3.1-flash-lite-preview",
    )

    instructor_instructions = instructions.strip()
    system_instruction = (
        "You write multiple-choice items for an instructor's course. "
        "Every question MUST be answerable using ONLY facts from documents retrieved via "
        "the file search tool. "
        "Do not write questions about: this conversation, your instructions, JSON schemas, "
        "how to generate questions, or what the user asked you to do. "
        "Those meta topics are forbidden even if they appear in retrieved snippets. "
        "Prefer concrete concepts, definitions, procedures, and scenarios from the course text. "
        "Write each question stem as a direct assessment (like a real exam). "
        "Do NOT begin stems with framing such as: 'According to the course materials', "
        "'Based on the provided text', 'The materials state that', or similar references "
        "to documents or this task—students should not see meta-language about sources."
    )
    if instructor_instructions:
        system_instruction = (
            f"{system_instruction}\n\nInstructor emphasis (still grounded in materials only): "
            f"{instructor_instructions}"
        )

    user_prompt = (
        f"Return exactly {question_count} multiple-choice questions as JSON matching the "
        "response schema. "
        "Use file search to read the chapter materials, then test students on that subject matter. "
        "Include one clearly correct option and three plausible distractors per question. "
        "Question prompts must stand alone without phrases that refer to 'the materials', "
        "'the text', or 'the course documents'."
    )

    response = client.models.generate_content(
        model=generation_model,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=[
                types.Tool(
                    file_search=types.FileSearch(
                        file_search_store_names=[store_name],
                        top_k=20,
                    )
                )
            ],
            response_mime_type="application/json",
            response_json_schema=QUESTION_LIST_ADAPTER.json_schema(),
            temperature=0.2,
        ),
    )
    raw_citations = _extract_citations(
        response,
        file_display_names=file_display_names,
        single_material_display_name=single_upload_original_name,
    )
    citations = _merge_citations_by_source(
        raw_citations,
        file_display_names=file_display_names,
    )
    normalized_items = _validate_structured_questions(
        response,
        expected_count=question_count,
    )
    _assert_generated_content_is_safe(normalized_items)
    return normalized_items, citations
