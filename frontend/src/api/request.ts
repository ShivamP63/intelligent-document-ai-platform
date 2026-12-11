import { API_BASE_URL } from './client';

export const TOKEN_KEY = 'docai_token';

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

function detailMessage(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  // FastAPI validation errors arrive as a list; show the first readable message.
  if (Array.isArray(detail) && typeof detail[0]?.msg === 'string') return detail[0].msg.replace(/^Value error, /, '');
  if (status === 429) return 'Too many attempts. Please wait a few minutes and try again.';
  if (status >= 500) return 'The service had a problem. Please try again in a moment.';
  return `The request could not be completed (${status}).`;
}

export async function requestJson<T>(path: string, options?: RequestInit): Promise<T> {
  const headers = new Headers(options?.headers);
  const token = localStorage.getItem(TOKEN_KEY);
  if (token) headers.set('Authorization', `Bearer ${token}`);

  const response = await fetch(API_BASE_URL + path, { ...options, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, detailMessage(body, response.status));
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export function isAbort(error: unknown) {
  return error instanceof DOMException && error.name === 'AbortError';
}

export function errorMessage(error: unknown) {
  if (error instanceof TypeError) return 'Could not reach the service. Check your connection and try again.';
  return error instanceof Error ? error.message : 'Something went wrong. Please try again.';
}
