import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  FiChevronDown,
  FiChevronRight,
  FiEdit2,
  FiExternalLink,
  FiTrash2,
  FiUploadCloud,
  FiX,
} from "react-icons/fi";

import { privateApi } from "../../api/axios";
import { QUIZZES } from "../../api/endpoints";

import { formatApiError } from "./apiError";
import CreateQuestionModal from "./CreateQuestionModal";

type Difficulty = "EASY" | "MEDIUM" | "HARD";

interface MaterialItem {
  id: string;
  original_filename: string;
  processing_status: "PENDING" | "PROCESSING" | "READY" | "FAILED";
  processing_error: string;
}

interface CitationItem {
  title: string;
  uri?: string;
  source?: string;
  document_name?: string;
  snippet?: string;
  page_label?: string;
}

interface GeneratedQuestion {
  id: string;
  prompt: string;
  choices: string[];
  correct_index: number;
  difficulty: Difficulty;
}

export interface GenerateQuestionsModalProps {
  open: boolean;
  chapterId?: number | null;
  onClose: () => void;
  onSuccess?: () => void;
}

function LoadingSpinner({ sizeClass = "h-4 w-4" }: { sizeClass?: string }) {
  return (
    <span className={`relative inline-block ${sizeClass}`} aria-hidden>
      <span className="absolute inset-0 rounded-full border-2 border-[#2A2A2A]" />
      <span className="absolute inset-0 animate-spin rounded-full border-2 border-transparent border-t-[#EF6262]" />
    </span>
  );
}

function makeLocalId(): string {
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function tagStylesForGeneratedDifficulty(d: Difficulty): string {
  if (d === "EASY") return "bg-emerald-500/10 text-emerald-400";
  if (d === "MEDIUM") return "bg-amber-500/10 text-amber-400";
  return "bg-red-400/10 text-red-300";
}

function labelForGeneratedDifficulty(d: Difficulty): string {
  if (d === "EASY") return "Easy";
  if (d === "MEDIUM") return "Medium";
  return "Hard";
}

function isHttpUrl(uri: string): boolean {
  const trimmed = uri.trim();
  if (!trimmed) return false;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

function citationDisplayLabel(c: CitationItem): string {
  if (c.title?.trim()) return c.title.trim();
  const doc = c.document_name?.trim();
  if (doc) {
    const tail = doc.includes("/") ? doc.split("/").pop() : doc;
    return tail?.trim() || doc;
  }
  return "Source";
}

/** How many distinct materials/URLs the citation rows refer to (not row count). */
function distinctSourceCount(citations: CitationItem[]): number {
  const keys = new Set<string>();
  for (const c of citations) {
    const dn = c.document_name?.trim();
    if (dn) {
      const tail = dn.includes("/") ? (dn.split("/").pop() ?? dn) : dn;
      keys.add(`d:${tail}`);
      continue;
    }
    const u = c.uri?.trim();
    if (u) {
      keys.add(`u:${u}`);
      continue;
    }
    keys.add(`t:${citationDisplayLabel(c)}`);
  }
  return keys.size;
}

function sourcesPanelCountLabel(citations: CitationItem[]): string {
  const n = citations.length;
  const nSrc = distinctSourceCount(citations);
  if (nSrc === 1 && n === 1) return "1 excerpt";
  if (nSrc === 1) return `${n} excerpts · 1 source`;
  if (n === nSrc) return `${nSrc} sources`;
  return `${nSrc} sources · ${n} excerpts`;
}

function citationHoverText(c: CitationItem): string {
  const parts: string[] = [];
  if (c.snippet?.trim()) parts.push(c.snippet.trim());
  if (c.document_name?.trim()) parts.push(c.document_name.trim());
  return parts.join("\n\n");
}

function SharedSourcesSection({
  citations,
  open,
  onToggle,
  onHoverChip,
  onLeaveChip,
}: {
  citations: CitationItem[];
  open: boolean;
  onToggle: () => void;
  onHoverChip: (payload: { text: string; anchorLeft: number; anchorTop: number }) => void;
  onLeaveChip: () => void;
}) {
  if (citations.length === 0) return null;

  return (
    <div className="mb-4 rounded-[10px] border border-[#404040] bg-[#111111] px-4 py-3">
      <button
        type="button"
        onClick={onToggle}
        className="flex w-full items-center justify-between gap-2 text-left"
      >
        <span className="text-[14px] font-medium text-[#F1F5F9]">
          Sources used in this generation
        </span>
        <span className="flex shrink-0 items-center gap-2 text-right text-[12px] text-[#A1A1AA]">
          {sourcesPanelCountLabel(citations)}
          {open ? (
            <FiChevronDown className="h-4 w-4 shrink-0" />
          ) : (
            <FiChevronRight className="h-4 w-4 shrink-0" />
          )}
        </span>
      </button>
      {open && (
        <p className="mt-1 text-[12px] leading-[18px] text-[#71717A]">
          Grounding excerpts from your uploaded materials (hover over a tag for the full snippet).
        </p>
      )}
      {open ? (
        <div className="mt-3 flex flex-wrap gap-2">
          {citations.map((citation, citationIndex) => {
            const label = citationDisplayLabel(citation);
            const uri = citation.uri?.trim() ?? "";
            const showLink = isHttpUrl(uri);
            const hoverBody = citationHoverText(citation);

            return (
              <span
                key={`shared-cit-${citationIndex}`}
                className="relative inline-flex max-w-full items-center gap-1.5 rounded-full border border-[#404040]/80 bg-[#0F0F0F] py-1 pl-2.5 pr-2 text-[12px] leading-[18px] text-[#D4D4D8]"
                onMouseEnter={(e) => {
                  if (!hoverBody.trim()) return;
                  const r = e.currentTarget.getBoundingClientRect();
                  onHoverChip({
                    text: hoverBody,
                    anchorLeft: r.left + r.width / 2,
                    anchorTop: r.bottom,
                  });
                }}
                onMouseLeave={() => onLeaveChip()}
              >
                <span className="min-w-0 max-w-[220px] truncate font-medium text-[#E4E4E7]">
                  {label}
                </span>
                {citation.page_label ? (
                  <span className="shrink-0 rounded-md bg-[#262626] px-1.5 py-0.5 text-[10px] font-medium text-[#A1A1AA]">
                    {citation.page_label}
                  </span>
                ) : null}
                {showLink ? (
                  <a
                    href={uri}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="shrink-0 text-sky-400 hover:text-sky-300"
                    aria-label={`Open source link for ${label}`}
                    onClick={(e) => e.stopPropagation()}
                    onMouseEnter={(e) => e.stopPropagation()}
                  >
                    <FiExternalLink className="h-3.5 w-3.5" />
                  </a>
                ) : null}
              </span>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

const CITATION_POPOVER_MAX_WIDTH = 352;
const CITATION_POPOVER_MARGIN = 12;

function layoutCitationPopover(anchorLeft: number, anchorTop: number) {
  const vw = typeof window !== "undefined" ? window.innerWidth : 800;
  const width = Math.min(CITATION_POPOVER_MAX_WIDTH, vw - 2 * CITATION_POPOVER_MARGIN);
  const left = Math.max(
    CITATION_POPOVER_MARGIN,
    Math.min(anchorLeft - width / 2, vw - width - CITATION_POPOVER_MARGIN),
  );
  const top = anchorTop + 8;
  return { left, top, width };
}

function CitationSnippetPopover({
  text,
  anchorLeft,
  anchorTop,
  onMouseEnter,
  onMouseLeave,
}: {
  text: string;
  anchorLeft: number;
  anchorTop: number;
  onMouseEnter: () => void;
  onMouseLeave: () => void;
}) {
  const { left, top, width } = layoutCitationPopover(anchorLeft, anchorTop);
  return (
    <div
      role="tooltip"
      className="pointer-events-auto fixed z-[130] flex max-h-[min(24rem,65vh)] flex-col rounded-[10px] border border-[#404040] bg-[#0d0d0d] py-2.5 pl-3 pr-2 text-[#E4E4E7] shadow-[0_12px_40px_rgba(0,0,0,0.55)]"
      style={{ left, top, width }}
      onMouseEnter={onMouseEnter}
      onMouseLeave={onMouseLeave}
    >
      <div className="min-h-0 max-h-[min(22rem,60vh)] overflow-y-auto overscroll-contain pr-1">
        <p className="whitespace-pre-wrap wrap-break-word text-[13px] leading-[20px]">{text}</p>
      </div>
    </div>
  );
}

export default function GenerateQuestionsModal({
  open,
  chapterId,
  onClose,
  onSuccess,
}: GenerateQuestionsModalProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [materials, setMaterials] = useState<MaterialItem[]>([]);
  const [instructions, setInstructions] = useState("");
  const [questionCount, setQuestionCount] = useState("5");
  const [generated, setGenerated] = useState<GeneratedQuestion[]>([]);
  const [sharedCitations, setSharedCitations] = useState<CitationItem[]>([]);
  const [sourcesPanelOpen, setSourcesPanelOpen] = useState(true);
  const [snippetPopover, setSnippetPopover] = useState<{
    text: string;
    anchorLeft: number;
    anchorTop: number;
  } | null>(null);
  const hideSnippetTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [loadingMaterials, setLoadingMaterials] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [deletingMaterialId, setDeletingMaterialId] = useState<string | null>(null);
  const [editIndex, setEditIndex] = useState<number | null>(null);
  const [expandedChoiceIds, setExpandedChoiceIds] = useState<Set<string>>(
    () => new Set(),
  );
  const [showDiscardConfirm, setShowDiscardConfirm] = useState(false);

  const readyMaterials = useMemo(
    () => materials.filter((material) => material.processing_status === "READY"),
    [materials],
  );
  const hasProcessingMaterials = useMemo(
    () =>
      materials.some(
        (material) =>
          material.processing_status === "PENDING" ||
          material.processing_status === "PROCESSING",
      ),
    [materials],
  );

  const requestClose = useCallback(() => {
    if (generating || saving) {
      return;
    }
    if (generated.length > 0) {
      setShowDiscardConfirm(true);
      return;
    }
    onClose();
  }, [generated.length, generating, onClose, saving]);

  const confirmDiscardAndClose = useCallback(() => {
    setShowDiscardConfirm(false);
    setGenerated([]);
    setSharedCitations([]);
    setSourcesPanelOpen(true);
    setSnippetPopover(null);
    setExpandedChoiceIds(new Set());
    onClose();
  }, [onClose]);

  const clearSnippetHideTimer = useCallback(() => {
    if (hideSnippetTimerRef.current) {
      window.clearTimeout(hideSnippetTimerRef.current);
      hideSnippetTimerRef.current = null;
    }
  }, []);

  const scheduleSnippetHide = useCallback(() => {
    clearSnippetHideTimer();
    hideSnippetTimerRef.current = window.setTimeout(() => {
      setSnippetPopover(null);
      hideSnippetTimerRef.current = null;
    }, 200);
  }, [clearSnippetHideTimer]);

  const showSnippetPopover = useCallback(
    (payload: { text: string; anchorLeft: number; anchorTop: number }) => {
      clearSnippetHideTimer();
      setSnippetPopover(payload);
    },
    [clearSnippetHideTimer],
  );

  useEffect(() => {
    return () => clearSnippetHideTimer();
  }, [clearSnippetHideTimer]);

  const refreshMaterials = useCallback(async (targetChapterId: number) => {
    setLoadingMaterials(true);
    setApiError(null);
    try {
      const res = await privateApi.get<MaterialItem[]>(
        QUIZZES.QUESTION_GENERATION_MATERIALS(targetChapterId),
      );
      setMaterials(res.data);
    } catch (err) {
      setApiError(formatApiError(err, "Failed to load materials."));
    } finally {
      setLoadingMaterials(false);
    }
  }, []);

  useEffect(() => {
    if (!open || !chapterId) return;
    void refreshMaterials(chapterId);
  }, [chapterId, open, refreshMaterials]);

  useEffect(() => {
    if (!open || !chapterId || !hasProcessingMaterials) return;
    const timer = window.setInterval(() => {
      void refreshMaterials(chapterId);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [chapterId, hasProcessingMaterials, open, refreshMaterials]);

  useEffect(() => {
    if (open) return;
    setMaterials([]);
    setInstructions("");
    setQuestionCount("5");
    setGenerated([]);
    setSharedCitations([]);
    setSourcesPanelOpen(true);
    setSnippetPopover(null);
    setApiError(null);
    setLoadingMaterials(false);
    setUploading(false);
    setGenerating(false);
    setSaving(false);
    setDeletingMaterialId(null);
    setEditIndex(null);
    setExpandedChoiceIds(new Set());
    setShowDiscardConfirm(false);
  }, [open]);

  async function handleUploadFile(file: File) {
    if (!chapterId) return;
    setApiError(null);
    setUploading(true);
    try {
      const formData = new FormData();
      formData.append("file", file);
      await privateApi.post(QUIZZES.QUESTION_GENERATION_MATERIALS(chapterId), formData, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      await refreshMaterials(chapterId);
    } catch (err) {
      setApiError(formatApiError(err, "Failed to upload material."));
    } finally {
      setUploading(false);
    }
  }

  async function handleDeleteMaterial(materialId: string) {
    if (!chapterId) return;
    setApiError(null);
    setDeletingMaterialId(materialId);
    try {
      await privateApi.delete(
        QUIZZES.QUESTION_GENERATION_MATERIAL_DETAIL(chapterId, materialId),
      );
      await refreshMaterials(chapterId);
    } catch (err) {
      setApiError(
        formatApiError(err, "Failed to delete material. Please try again.", {
          hideDetailOnStatuses: [500, 502, 503],
        }),
      );
    } finally {
      setDeletingMaterialId(null);
    }
  }

  async function handleGenerateQuestions() {
    if (!chapterId) return;
    setApiError(null);
    setGenerating(true);
    setGenerated([]);
    setSharedCitations([]);
    setExpandedChoiceIds(new Set());

    const parsedCount = Number.parseInt(questionCount, 10);
    const clampedCount = Number.isNaN(parsedCount) ? 5 : Math.max(1, Math.min(25, parsedCount));

    try {
      const res = await privateApi.post<{
        questions: {
          prompt: string;
          choices: string[];
          correct_index: number;
          difficulty: Difficulty;
        }[];
        citations: CitationItem[];
      }>(QUIZZES.QUESTION_GENERATION_GENERATE(chapterId), {
        instructions: instructions.trim(),
        question_count: clampedCount,
      });
      const next = res.data.questions.map((item) => ({
        id: makeLocalId(),
        prompt: item.prompt,
        choices: item.choices,
        correct_index: item.correct_index,
        difficulty: item.difficulty,
      }));
      setSharedCitations(res.data.citations ?? []);
      setSourcesPanelOpen(true);
      setGenerated(next);
      setExpandedChoiceIds(new Set(next.map((q) => q.id)));
    } catch (err) {
      setApiError(formatApiError(err, "Failed to generate questions."));
    } finally {
      setGenerating(false);
    }
  }

  async function handleSaveGeneratedQuestions() {
    if (!chapterId || generated.length === 0) return;
    setApiError(null);
    setSaving(true);
    try {
      await privateApi.post(QUIZZES.QUESTION_IMPORT_BY_CHAPTER(chapterId), {
        overwrite_existing: false,
        questions: generated.map((item) => ({
          prompt: item.prompt.trim(),
          choices: item.choices.map((choice) => choice.trim()),
          correct_index: item.correct_index,
          difficulty: item.difficulty,
          is_ai_generated: true,
          ai_citations: sharedCitations,
        })),
      });
      onSuccess?.();
      onClose();
    } catch (err) {
      setApiError(formatApiError(err, "Failed to save generated questions."));
    } finally {
      setSaving(false);
    }
  }

  const editingQuestion = editIndex != null ? generated[editIndex] : null;

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-[110] flex items-center justify-center bg-black/70 p-4">
      <button
        type="button"
        onClick={() => {
          if (showDiscardConfirm) return;
          requestClose();
        }}
        className="fixed inset-0 z-0 cursor-default"
        aria-label="Close modal backdrop"
      />
      <div className="relative z-10 w-full max-w-[860px] overflow-hidden rounded-[12px] border border-[#404040] bg-[#1A1A1A] text-[#F1F5F9]">
        <div className="flex items-center justify-between border-b border-[#404040] px-6 py-4">
          <h2 className="text-[20px] font-medium">
            {generated.length > 0 ? "Review Generated Questions" : "Generate Questions"}
          </h2>
          <button
            type="button"
            onClick={() => {
              if (showDiscardConfirm) return;
              requestClose();
            }}
            disabled={generating || saving}
            className="grid h-8 w-8 place-items-center rounded-[8px] hover:bg-[#202020] disabled:cursor-not-allowed disabled:opacity-60"
            aria-label="Close"
          >
            <FiX className="h-5 w-5 text-[#A1A1AA]" />
          </button>
        </div>

        <div className="max-h-[calc(100vh-220px)] overflow-y-auto px-6 py-5">
          {apiError && (
            <div className="mb-4 rounded-[8px] border border-[#F87171] bg-[#F87171]/10 px-3 py-2 text-[13px] text-[#F87171]">
              {apiError}
            </div>
          )}

          {generating ? (
            <div className="flex min-h-[360px] flex-col items-center justify-center gap-3 rounded-[10px] border border-[#404040] bg-[#151515] p-6 text-center">
              <LoadingSpinner sizeClass="h-10 w-10" />
              <p className="text-[14px] text-[#D4D4D8]">Generating questions...</p>
            </div>
          ) : generated.length === 0 ? (
            <div className="space-y-5">
              <div className="rounded-[10px] border border-[#404040] bg-[#151515] p-4">
                <div className="flex items-center justify-between gap-3">
                  <h3 className="text-[15px] font-medium">Materials</h3>
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={uploading || generating || saving || !chapterId}
                    className="inline-flex h-9 items-center gap-2 rounded-[6px] border border-[#404040] px-3 text-[13px] text-[#F1F5F9] hover:bg-[#202020] disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    <FiUploadCloud className="h-4 w-4" />
                    {uploading ? "Uploading..." : "Upload Material"}
                  </button>
                  <input
                    ref={fileInputRef}
                    type="file"
                    className="hidden"
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      if (file) {
                        void handleUploadFile(file);
                      }
                      event.target.value = "";
                    }}
                  />
                </div>
                <div className="mt-3 space-y-2">
                  {loadingMaterials && (
                    <p className="text-[13px] text-[#A1A1AA]">Loading materials...</p>
                  )}
                  {!loadingMaterials && materials.length === 0 && (
                    <p className="text-[13px] text-[#A1A1AA]">
                      No materials linked to this chapter yet.
                    </p>
                  )}
                  {materials.map((material) => (
                    <div
                      key={material.id}
                      className="flex items-center justify-between rounded-[8px] border border-[#404040] bg-[#0F0F0F] px-3 py-2"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-[13px] text-[#F1F5F9]">
                          {material.original_filename}
                        </p>
                        <p className="text-[12px] text-[#A1A1AA]">
                          Status: {material.processing_status}
                        </p>
                        {material.processing_error && (
                          <p className="text-[12px] text-[#F87171]">
                            {material.processing_error}
                          </p>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => void handleDeleteMaterial(material.id)}
                        disabled={
                          deletingMaterialId !== null || uploading || generating || saving
                        }
                        className="grid h-8 w-8 place-items-center rounded-[6px] text-[#A1A1AA] hover:bg-[#202020] disabled:cursor-not-allowed disabled:opacity-60"
                        aria-label="Delete material"
                      >
                        <FiTrash2 className="h-4 w-4" />
                      </button>
                    </div>
                  ))}
                </div>
              </div>

              <div className="space-y-3">
                <label className="block">
                  <span className="text-[13px] text-[#A1A1AA]">
                    Instructions (Optional)
                  </span>
                  <textarea
                    value={instructions}
                    onChange={(event) => setInstructions(event.target.value)}
                    placeholder="Example: Focus on applied scenarios or specific topics to emphasize."
                    disabled={generating || saving || uploading}
                    className="mt-1 h-24 w-full resize-none rounded-[8px] border border-[#404040] bg-[#151515] p-3 text-[14px] text-[#F1F5F9] outline-none focus:border-[#6B6B6B]"
                  />
                </label>

                <label className="block max-w-[220px]">
                  <span className="text-[13px] text-[#A1A1AA]">Question Count (1-25)</span>
                  <input
                    type="number"
                    min={1}
                    max={25}
                    value={questionCount}
                    onChange={(event) => setQuestionCount(event.target.value)}
                    disabled={generating || saving || uploading}
                    className="mt-1 h-10 w-full rounded-[8px] border border-[#404040] bg-[#151515] px-3 text-[14px] text-[#F1F5F9] outline-none focus:border-[#6B6B6B]"
                  />
                </label>
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              <SharedSourcesSection
                citations={sharedCitations}
                open={sourcesPanelOpen}
                onToggle={() => setSourcesPanelOpen((o) => !o)}
                onHoverChip={showSnippetPopover}
                onLeaveChip={scheduleSnippetHide}
              />
              {generated.map((question, index) => {
                const expanded = expandedChoiceIds.has(question.id);
                const choiceLabels = ["A", "B", "C", "D"] as const;

                return (
                  <div
                    key={question.id}
                    className="rounded-[8px] border border-[#404040] bg-[#151515]"
                  >
                    <div className="flex items-start justify-between gap-4 p-4">
                      <div className="min-w-0 flex-1 pr-4">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={
                              "inline-flex h-[26px] items-center rounded-[4px] px-2 text-[12px] font-medium leading-[18px] " +
                              "bg-sky-500/10 text-sky-300"
                            }
                          >
                            AI draft
                          </span>
                          <span
                            className={
                              "inline-flex h-[26px] items-center rounded-[4px] px-2 text-[12px] font-medium leading-[18px] " +
                              tagStylesForGeneratedDifficulty(question.difficulty)
                            }
                          >
                            {labelForGeneratedDifficulty(question.difficulty)}
                          </span>
                        </div>
                        <p className="mt-2 text-[14px] font-normal leading-[23px] tracking-[-0.1504px] text-[#F1F5F9]">
                          {question.prompt}
                        </p>
                      </div>
                      <div className="flex flex-col gap-3">
                        <button
                          type="button"
                          onClick={() => setEditIndex(index)}
                          className="grid h-8 w-8 place-items-center rounded-[6px] hover:bg-[#202020]"
                          aria-label="Edit generated question"
                        >
                          <FiEdit2 className="h-4 w-4 text-[#A1A1AA]" />
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedChoiceIds((prev) => {
                              const next = new Set(prev);
                              if (next.has(question.id)) next.delete(question.id);
                              else next.add(question.id);
                              return next;
                            })
                          }
                          aria-label={expanded ? "Collapse choices" : "Expand choices"}
                          className="grid h-8 w-8 place-items-center rounded-[6px] hover:bg-[#202020]"
                        >
                          <FiChevronDown
                            className={
                              "h-4 w-4 text-[#A1A1AA] transition-transform " +
                              (expanded ? "rotate-180" : "")
                            }
                          />
                        </button>
                      </div>
                    </div>
                    {expanded && (
                      <div className="border-t border-[#404040]/50 px-4 pb-4 pt-3">
                        <p className="text-[13px] font-medium leading-[20px] text-[#A1A1AA]">
                          Answer choices
                        </p>
                        <div className="mt-2 flex flex-col gap-2">
                          {question.choices.map((text, choiceIndex) => {
                            const isCorrect = choiceIndex === question.correct_index;
                            return (
                              <div
                                key={`${question.id}-choice-${choiceIndex}`}
                                className={
                                  "flex items-center gap-3 rounded-[6px] border px-3 py-2 text-[13px] leading-[20px] " +
                                  (isCorrect
                                    ? "border-emerald-500/30 bg-emerald-500/10"
                                    : "border-[#404040]/30 bg-[#0A0A0A]")
                                }
                              >
                                <span className="w-6 text-[#A1A1AA]">
                                  {choiceLabels[choiceIndex]}.
                                </span>
                                <span
                                  className={
                                    isCorrect ? "text-emerald-400" : "text-[#F1F5F9]"
                                  }
                                >
                                  {text}
                                </span>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-3 border-t border-[#404040] px-6 py-4">
          <button
            type="button"
            onClick={() => {
              if (showDiscardConfirm) return;
              requestClose();
            }}
            disabled={generating || saving}
            className="h-10 rounded-[6px] border border-[#404040] px-4 text-[14px] text-[#F1F5F9] hover:bg-[#202020] disabled:cursor-not-allowed disabled:opacity-60"
          >
            Cancel
          </button>
          {generated.length === 0 ? (
            <button
              type="button"
              onClick={() => void handleGenerateQuestions()}
              disabled={
                generating ||
                uploading ||
                deletingMaterialId !== null ||
                !chapterId ||
                readyMaterials.length === 0
              }
              className="h-10 rounded-[6px] bg-[#F87171] px-4 text-[14px] font-medium text-white hover:bg-[#EF6262] disabled:cursor-not-allowed disabled:opacity-60"
            >
              {generating ? "Generating..." : "Generate Questions"}
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void handleSaveGeneratedQuestions()}
              disabled={saving || generated.length === 0}
              className="h-10 rounded-[6px] bg-[#F87171] px-4 text-[14px] font-medium text-white hover:bg-[#EF6262] disabled:cursor-not-allowed disabled:opacity-60"
            >
              {saving ? "Saving..." : `Add ${generated.length} to Question Bank`}
            </button>
          )}
        </div>
      </div>

      {showDiscardConfirm && (
        <div
          className="fixed inset-0 z-[120] flex items-center justify-center bg-black/75 p-4"
          role="alertdialog"
          aria-modal="true"
          aria-labelledby="discard-generated-title"
          aria-describedby="discard-generated-desc"
        >
          <button
            type="button"
            className="absolute inset-0 cursor-default"
            aria-label="Dismiss discard dialog backdrop"
            onClick={() => setShowDiscardConfirm(false)}
          />
          <div className="relative z-10 w-full max-w-md rounded-[12px] border border-[#404040] bg-[#1A1A1A] p-6 shadow-xl">
            <h3
              id="discard-generated-title"
              className="text-[18px] font-medium text-[#F1F5F9]"
            >
              Discard generated questions?
            </h3>
            <p
              id="discard-generated-desc"
              className="mt-2 text-[14px] leading-[22px] text-[#A1A1AA]"
            >
              You have {generated.length} generated question
              {generated.length === 1 ? "" : "s"} that{" "}
              {generated.length === 1 ? "is" : "are"} not saved to the question bank yet.
              If you leave now, {generated.length === 1 ? "it" : "they"} will be lost.
            </p>
            <div className="mt-6 flex justify-end gap-3">
              <button
                type="button"
                onClick={() => setShowDiscardConfirm(false)}
                className="h-10 rounded-[6px] border border-[#404040] px-4 text-[14px] text-[#F1F5F9] hover:bg-[#202020]"
              >
                Stay
              </button>
              <button
                type="button"
                onClick={confirmDiscardAndClose}
                className="h-10 rounded-[6px] bg-[#F87171] px-4 text-[14px] font-medium text-white hover:bg-[#EF6262]"
              >
                Discard
              </button>
            </div>
          </div>
        </div>
      )}

      <CreateQuestionModal
        key={editingQuestion ? editingQuestion.id : "generate-edit-closed"}
        open={editIndex != null}
        onClose={() => setEditIndex(null)}
        editQuestionId={editIndex ?? undefined}
        initialValue={
          editingQuestion
            ? {
                prompt: editingQuestion.prompt,
                choices: editingQuestion.choices,
                correctIndex: editingQuestion.correct_index,
                difficulty: editingQuestion.difficulty.toLowerCase() as "easy" | "medium" | "hard",
                is_active: true,
              }
            : undefined
        }
        onSave={(data, qid) => {
          if (qid == null) return;
          setGenerated((prev) =>
            prev.map((item, index) => {
              if (index !== qid) return item;
              return {
                ...item,
                prompt: data.prompt,
                choices: data.choices,
                correct_index: data.correctIndex,
                difficulty: data.difficulty.toUpperCase() as Difficulty,
              };
            }),
          );
          setEditIndex(null);
        }}
        onDelete={async (questionId) => {
          const removeId = generated[questionId]?.id;
          setGenerated((prev) => prev.filter((_, i) => i !== questionId));
          if (removeId) {
            setExpandedChoiceIds((prev) => {
              const next = new Set(prev);
              next.delete(removeId);
              return next;
            });
          }
          setEditIndex(null);
        }}
      />

      {snippetPopover ? (
        <CitationSnippetPopover
          text={snippetPopover.text}
          anchorLeft={snippetPopover.anchorLeft}
          anchorTop={snippetPopover.anchorTop}
          onMouseEnter={clearSnippetHideTimer}
          onMouseLeave={scheduleSnippetHide}
        />
      ) : null}
    </div>
  );
}
