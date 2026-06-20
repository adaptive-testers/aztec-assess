import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosError } from "axios";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Mock } from "vitest";

import { privateApi } from "../../api/axios";
import { QUIZZES } from "../../api/endpoints";
import GenerateQuestionsModal from "../../features/InstructorCourse/GenerateQuestionsModal";

vi.mock("../../api/axios", () => ({
  privateApi: {
    get: vi.fn(),
    post: vi.fn(),
    delete: vi.fn(),
  },
}));

vi.mock("../../features/InstructorCourse/CreateQuestionModal", () => ({
  default: () => null,
}));

function makeAxiosError(detail: string, status = 500): AxiosError {
  const error = new AxiosError(detail);
  (error as unknown as { response: unknown }).response = {
    data: { detail },
    status,
  };
  return error;
}

function makeRateLimitAxiosError(detail: string, retryAfter: number): AxiosError {
  const error = new AxiosError(detail);
  (error as unknown as { response: unknown }).response = {
    data: { detail, retry_after: retryAfter, scope: "user", window: "minute", limit: 2 },
    status: 429,
  };
  return error;
}

function renderModal() {
  return render(
    <GenerateQuestionsModal
      open
      chapterId={1}
      onClose={vi.fn()}
      onSuccess={vi.fn()}
    />,
  );
}

describe("GenerateQuestionsModal", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows backend detail when loading materials fails", async () => {
    (privateApi.get as Mock).mockRejectedValueOnce(
      makeAxiosError("Failed to fetch materials from backend."),
    );

    renderModal();

    expect(
      await screen.findByText("Failed to fetch materials from backend."),
    ).toBeInTheDocument();
  });

  it("shows backend detail when material upload fails", async () => {
    const user = userEvent.setup();
    (privateApi.get as Mock).mockResolvedValueOnce({ data: [] });
    (privateApi.post as Mock).mockRejectedValueOnce(
      makeAxiosError("GCS upload failed."),
    );

    renderModal();

    await screen.findByText("No materials linked to this chapter yet.");
    const input = document.querySelector("input[type='file']") as HTMLInputElement;
    await user.upload(input, new File(["notes"], "notes.txt", { type: "text/plain" }));

    expect(await screen.findByText("GCS upload failed.")).toBeInTheDocument();
  });

  it("shows generic message when deleting material fails with 5xx", async () => {
    const user = userEvent.setup();
    (privateApi.get as Mock).mockResolvedValueOnce({
      data: [
        {
          id: "material-1",
          original_filename: "notes.txt",
          processing_status: "FAILED",
          processing_error: "file index failed",
        },
      ],
    });
    (privateApi.delete as Mock).mockRejectedValueOnce(
      makeAxiosError("Failed to delete object in storage."),
    );

    renderModal();

    await screen.findByText("notes.txt");
    await user.click(screen.getByRole("button", { name: "Delete material" }));

    expect(
      await screen.findByText("Failed to delete material. Please try again."),
    ).toBeInTheDocument();
  });

  it("shows backend detail when generation fails", async () => {
    const user = userEvent.setup();
    (privateApi.get as Mock).mockResolvedValueOnce({
      data: [
        {
          id: "material-1",
          original_filename: "notes.txt",
          processing_status: "READY",
          processing_error: "",
        },
      ],
    });
    (privateApi.post as Mock).mockRejectedValueOnce(
      makeAxiosError("GEMINI_API_KEY is not configured.", 503),
    );

    renderModal();

    await screen.findByText("notes.txt");
    await user.click(screen.getByRole("button", { name: "Generate Questions" }));

    expect(
      await screen.findByText("GEMINI_API_KEY is not configured."),
    ).toBeInTheDocument();
  });

  it("shows retry hint when backend returns 429 with retry_after", async () => {
    const user = userEvent.setup();
    (privateApi.get as Mock).mockResolvedValueOnce({
      data: [
        {
          id: "material-1",
          original_filename: "notes.txt",
          processing_status: "READY",
          processing_error: "",
        },
      ],
    });
    (privateApi.post as Mock).mockRejectedValueOnce(
      makeRateLimitAxiosError("AI request rate limit exceeded.", 45),
    );

    renderModal();

    await screen.findByText("notes.txt");
    await user.click(screen.getByRole("button", { name: "Generate Questions" }));

    expect(
      await screen.findByText("AI request rate limit exceeded. Try again in 45s."),
    ).toBeInTheDocument();
  });

  it("shows backend detail when saving generated questions fails", async () => {
    const user = userEvent.setup();
    (privateApi.get as Mock).mockResolvedValueOnce({
      data: [
        {
          id: "material-1",
          original_filename: "notes.txt",
          processing_status: "READY",
          processing_error: "",
        },
      ],
    });
    (privateApi.post as Mock).mockImplementation((url: string) => {
      if (url === QUIZZES.QUESTION_GENERATION_GENERATE(1)) {
        return Promise.resolve({
          data: {
            questions: [
              {
                prompt: "What is Python?",
                choices: ["Snake", "Language", "Bird", "Car"],
                correct_index: 1,
                difficulty: "EASY",
              },
            ],
            citations: [],
          },
        });
      }
      if (url === QUIZZES.QUESTION_IMPORT_BY_CHAPTER(1)) {
        return Promise.reject(makeAxiosError("Failed to import generated questions."));
      }
      return Promise.resolve({ data: [] });
    });

    renderModal();

    await screen.findByText("notes.txt");
    await user.click(screen.getByRole("button", { name: "Generate Questions" }));
    await screen.findByText("What is Python?");

    await user.click(screen.getByRole("button", { name: "Add 1 to Question Bank" }));

    await waitFor(() =>
      expect(
        screen.getByText("Failed to import generated questions."),
      ).toBeInTheDocument(),
    );
  });
});
