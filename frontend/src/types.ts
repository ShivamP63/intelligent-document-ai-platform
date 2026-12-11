export type Processing = {
  status: 'queued' | 'running' | 'succeeded' | 'failed';
  attempts: number;
  max_attempts: number;
  created_at: string;
  finished_at?: string | null;
};

export const isProcessing = (p?: Processing | null) => p?.status === 'queued' || p?.status === 'running';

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
