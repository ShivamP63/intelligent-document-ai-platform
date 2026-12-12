export type Processing = {
  status: 'queued' | 'running' | 'succeeded' | 'failed';
  attempts: number;
  max_attempts: number;
  created_at: string;
  finished_at?: string | null;
  started_at?: string | null;
  /** When a queued retry is due. */
  run_after?: string | null;
  step?: 'chunking' | 'classifying' | 'embedding' | null;
  progress_done?: number | null;
  progress_total?: number | null;
};

export const isProcessing = (p?: Processing | null) => p?.status === 'queued' || p?.status === 'running';

/** Share of the indexing done (0 to 1), when the job reports counts. */
export function progressShare(p?: Processing | null): number | null {
  if (p?.status !== 'running' || p.step !== 'embedding' || !p.progress_total) return null;
  return Math.min(1, (p.progress_done ?? 0) / p.progress_total);
}

/** What a queued or running job is doing, in words. */
export function processingStage(p: Processing): string {
  const attempt = p.attempts > 1 ? ` (attempt ${p.attempts} of ${p.max_attempts})` : '';
  if (p.status === 'queued') {
    const retrying = p.attempts > 0 && p.run_after && new Date(p.run_after).getTime() > Date.now();
    return retrying ? `Retrying shortly after a problem (attempt ${p.attempts + 1} of ${p.max_attempts})` : 'Waiting to start';
  }
  switch (p.step) {
    case 'chunking': return `Splitting the pages into passages${attempt}`;
    case 'classifying': return `Working out the document type${attempt}`;
    case 'embedding':
      return p.progress_total
        ? `Indexing for search: ${p.progress_done ?? 0} of ${p.progress_total} passages${attempt}`
        : `Indexing for search${attempt}`;
    default: return `Starting${attempt}`;
  }
}

export type DocumentSummary = {
  classification?: Classification | null;
  /** The latest background processing job (search indexing and classification). */
  processing?: Processing | null;
  id: string;
  original_filename: string;
  size_bytes: number;
  page_count: number;
  status: string;
  created_at: string;
};

export type DocumentPage = { page_number: number; extracted_text: string };

export type Account = { email: string; created_at: string };

export type Classification = {
  label: string;
  label_name: string;
  confidence: number;
  low_confidence: boolean;
  recognised: boolean;
  scores: Record<string, number>;
  model_version: string;
  created_at: string;
};

type ClassScores = { precision: number; recall: number; 'f1-score': number; support: number };
type Evaluation = {
  accuracy: number;
  macro_f1: number;
  per_class: Record<string, ClassScores>;
  confusion_matrix: { labels: string[]; matrix: number[][] };
};

export type ModelCard = {
  version: string;
  task: string;
  trained_at: string;
  labels: Record<string, string>;
  low_confidence_below: number;
  dataset: {
    source: string;
    sampled: number;
    dropped: Record<string, number>;
    splits: Record<'train' | 'validation' | 'test', { documents: number; published: string; per_class: Record<string, number> }>;
  };
  settings: { model: string; C: number; features: number; max_chars: number; scikit_learn: string };
  metrics: {
    test: Evaluation;
    test_majority_class_baseline: { predicts: string; accuracy: number; macro_f1: number };
    test_confidence: { threshold: number; share_below_threshold: number; accuracy_at_or_above: number | null; accuracy_below: number | null };
    test_if_metadata_not_removed: { macro_f1: number };
    recognition: {
      similarity_threshold: number;
      test_documents_not_recognised: number;
      other_documents: { documents: number; outcomes: Record<string, number> };
    };
    test_pdf_path?: { documents: number; accuracy: number | null; agreement_with_text_path: number | null };
  };
};

export type ExcerptSegment = { text: string; match: boolean };

export type SearchHit = {
  chunk_id: number;
  document_id: string;
  filename: string;
  page_number: number;
  score: number;
  excerpt: ExcerptSegment[];
};

export type SearchMode = 'keyword' | 'semantic' | 'hybrid';

export type SearchResponse = { query: string; mode: SearchMode; match: 'all' | 'any' | null; results: SearchHit[] };

/** A place in a document: what search results and citations open. */
export type PageRef = { document_id: string; page_number: number };

export type Citation = PageRef & {
  /** The [n] used in the answer text. */
  number: number;
  chunk_id: number;
  filename: string;
  /** The passage the answer relied on. */
  text: string;
};

export type AnswerResponse = {
  question: string;
  /** answered: written by the model from the passages; quoted: the closest sentences; not_found: no answer in the documents. */
  status: 'answered' | 'quoted' | 'not_found';
  /** Plain text with [n] citation markers. */
  answer: string | null;
  citations: Citation[];
  provider: string | null;
  model: string | null;
  fallback_reason: 'not_configured' | 'rate_limited' | 'model_error' | 'uncited' | null;
  prompt_version: string;
  questions_left_today: number;
};
