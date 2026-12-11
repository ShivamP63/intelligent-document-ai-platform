export type DocumentSummary = {
  id: string;
  original_filename: string;
  size_bytes: number;
  page_count: number;
  status: string;
  created_at: string;
};

export type DocumentPage = { page_number: number; extracted_text: string };

export type Account = { email: string; created_at: string };
