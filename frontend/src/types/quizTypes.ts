export type AttemptStatus = "IN_PROGRESS" | "COMPLETED";
export type Difficulty = "EASY" | "MEDIUM" | "HARD";

export interface Topic {
  id: string; // UUID
  course_id: string; // UUID
  name: string;
  created_at: string;
}

export interface Chapter {
  id: number;
  title: string;
  order_index: number | null;
  course: string;
}

export interface InstructorChapter {
  id: number;
  title: string;
  order_index: number | null;
  course?: string;
}

export interface Quiz {
  id: number;
  chapter: Chapter;
  title: string;
  num_questions: number;
  is_published: boolean;
  created_at: string;
  attempt_status: AttemptStatus | null;
  attempt_id: number | null;
}

export interface InstructorQuiz {
  id: number;
  chapter: number;
  title: string;
  adaptive_enabled: boolean;
  selection_mode: "BANK" | "FIXED";
  num_questions: number;
  is_published: boolean;
  created_at: string;
}

export interface Question {
  id: number;
  prompt: string;
  choices: string[];
  difficulty: Difficulty;
  topics?: string[];
}

export interface InstructorQuestion {
  id: number;
  chapter: number;
  prompt: string;
  choices: string[];
  correct_index: number;
  difficulty: Difficulty;
  created_by?: number;
  is_ai_generated?: boolean;
  ai_review_status?: "PENDING_REVIEW" | "APPROVED";
  ai_citations?: {
    title: string;
    uri?: string;
    source?: string;
    document_name?: string;
    snippet?: string;
    page_label?: string;
  }[];
  is_active: boolean;
  created_at: string;
  topics?: string[];
}

export interface QuizAttempt {
  id: number;
  quiz: number;
  student: number;
  status: AttemptStatus;
  started_at: string;
  ended_at: string | null;
  score_percent: number | null;
  num_answered: number;
  num_correct: number;
  current_difficulty: Difficulty;
  current_question: Question | null;
}
