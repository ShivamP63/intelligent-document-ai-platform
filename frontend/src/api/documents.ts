// One place that decides between the real API and the browser-only demo, so components
// never need to know which one is in use.
import type { Account, DocumentPage, DocumentSummary } from '../types';
import { deleteDemoDocument, getDemoDocuments, getDemoPages, isHostedDemo, uploadDemoDocument } from './demo';
import { requestJson } from './request';

export function listDocuments(signal?: AbortSignal): Promise<DocumentSummary[]> {
  return isHostedDemo ? Promise.resolve(getDemoDocuments()) : requestJson('/api/documents', { signal });
}

export function getPages(id: string, signal?: AbortSignal): Promise<DocumentPage[]> {
  return isHostedDemo ? Promise.resolve(getDemoPages(id)) : requestJson(`/api/documents/${id}/pages`, { signal });
}

export function uploadDocument(file: File): Promise<DocumentSummary> {
  if (isHostedDemo) return uploadDemoDocument(file);
  const form = new FormData();
  form.append('file', file);
  return requestJson('/api/documents', { method: 'POST', body: form });
}

export async function deleteDocument(id: string): Promise<void> {
  if (isHostedDemo) return deleteDemoDocument(id);
  await requestJson<void>(`/api/documents/${id}`, { method: 'DELETE' });
}

export function getAccount(signal?: AbortSignal): Promise<Account | null> {
  return isHostedDemo ? Promise.resolve(null) : requestJson('/api/auth/me', { signal });
}
