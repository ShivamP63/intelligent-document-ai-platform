import { useEffect, useRef, useState } from 'react';
import { getPages } from '../api/documents';
import { errorMessage, isAbort } from '../api/request';
import { fileSize, plural, uploadedAt } from '../format';
import type { DocumentPage, DocumentSummary } from '../types';

type Props = {
  document: DocumentSummary | undefined;
  onDelete: (doc: DocumentSummary) => Promise<void>;
  onError: (error: unknown) => void;
  /** Absent in the browser-only demo, which has no classifier. */
  onClassify?: (doc: DocumentSummary) => Promise<void>;
  onShowModel?: () => void;
};

// Pages are stored with the id they belong to, so a slow response for one document can
// never be shown under another, and the reader never shows a stale page list.
type Loaded = { id: string; pages: DocumentPage[] } | { id: string; error: string };

export default function Reader({ document: doc, onDelete, onError, onClassify, onShowModel }: Props) {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [copied, setCopied] = useState(0);
  const [classifying, setClassifying] = useState(false);
  const content = useRef<HTMLDivElement>(null);
  const id = doc?.id ?? '';

  useEffect(() => {
    setConfirming(false);
    content.current?.scrollTo?.({ top: 0 });
    if (!id) return;
    const controller = new AbortController();
    getPages(id, controller.signal)
      .then(pages => setLoaded({ id, pages }))
      .catch(error => {
        if (isAbort(error)) return;
        setLoaded({ id, error: errorMessage(error) });
        onError(error);
      });
    return () => controller.abort();
  }, [id, onError]);

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(0), 2000);
    return () => clearTimeout(timer);
  }, [copied]);

  if (!doc) {
    return <section className="reader-panel" aria-labelledby="reader-title">
      <div className="panel-head"><h2 id="reader-title">Extracted pages</h2></div>
      <div className="reader-empty">
        <span className="empty-sheets" aria-hidden="true"><i /><i /></span>
        <h3>Your document reader</h3>
        <p>Upload a PDF, or select one from your library, to read its extracted text.</p>
      </div>
    </section>;
  }

  const current = loaded?.id === id ? loaded : null;
  const pages = current && 'pages' in current ? current.pages : [];

  async function remove() {
    setDeleting(true);
    try { await onDelete(doc!); } finally { setDeleting(false); setConfirming(false); }
  }

  async function classify() {
    setClassifying(true);
    try { await onClassify!(doc!); } finally { setClassifying(false); }
  }

  async function copy(page: DocumentPage) {
    try {
      await navigator.clipboard.writeText(page.extracted_text);
      setCopied(page.page_number);
    } catch {
      onError(new Error('Copying is blocked in this browser. Select the text and copy it instead.'));
    }
  }

  return <section className="reader-panel" aria-labelledby="reader-title">
    <div className="panel-head">
      <h2 id="reader-title">Extracted pages</h2>
      {pages.length > 1 && <label className="page-jump">
        <span className="visually-hidden">Go to page</span>
        <select value="" onChange={event => {
          window.document.getElementById(`page-${event.target.value}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }}>
          <option value="" disabled>Go to page…</option>
          {pages.map(p => <option key={p.page_number} value={p.page_number}>Page {p.page_number}</option>)}
        </select>
      </label>}
    </div>
    <div className="reader-content" ref={content}>
      <header className="reader-header">
        <div>
          <h3 className="document-name">{doc.original_filename}</h3>
          <p className="document-meta">{plural(doc.page_count, 'page')} · {fileSize(doc.size_bytes)} · {uploadedAt(doc.created_at)}</p>
        </div>
        {!confirming
          ? <button type="button" className="quiet-button danger" onClick={() => setConfirming(true)}>Delete</button>
          : <div className="confirm" role="group" aria-label="Confirm delete">
              <span>Delete this document and its text?</span>
              <button type="button" className="danger-solid" disabled={deleting} onClick={remove}>{deleting ? 'Deleting…' : 'Delete'}</button>
              <button type="button" className="quiet-button" disabled={deleting} onClick={() => setConfirming(false)}>Cancel</button>
            </div>}
      </header>
      {onClassify && <DocumentType doc={doc} classifying={classifying} onClassify={classify} onShowModel={onShowModel} />}
      {!current && <div className="page-skeleton" aria-label="Loading pages"><span /><span /><span /></div>}
      {current && 'error' in current && <p className="panel-note">The pages could not be loaded. {current.error}</p>}
      {pages.map(page => <article className="page" id={`page-${page.page_number}`} key={page.page_number}>
        <div className="page-head">
          <h4>Page {page.page_number}</h4>
          {page.extracted_text && <button type="button" className="text-button" onClick={() => copy(page)}
            aria-label={`Copy text of page ${page.page_number}`}>{copied === page.page_number ? 'Copied' : 'Copy text'}</button>}
        </div>
        <pre>{page.extracted_text || 'No selectable text on this page.'}</pre>
      </article>)}
    </div>
  </section>;
}

function DocumentType({ doc, classifying, onClassify, onShowModel }: {
  doc: DocumentSummary; classifying: boolean; onClassify: () => void; onShowModel?: () => void;
}) {
  const result = doc.classification;
  const unsure = result && (!result.recognised || result.low_confidence);
  const percent = result ? `${Math.round(result.confidence * 100)}%` : '';
  return <div className={`doc-type${unsure ? ' uncertain' : ''}`}>
    <span className="doc-type-label">Document type</span>
    {result
      ? <span className="doc-type-value">
          <span className="type-chip">{result.recognised ? result.label_name : 'Not recognised'}</span>
          <span className="type-confidence">{result.recognised
            ? `${percent} confidence${result.low_confidence ? ' · uncertain' : ''}`
            : `Closest type: ${result.label_name} (${percent})`}</span>
        </span>
      : <button type="button" className="quiet-button" disabled={classifying} onClick={onClassify}>
          {classifying ? 'Classifying…' : 'Classify document'}</button>}
    {onShowModel && <button type="button" className="text-button" onClick={onShowModel}>How this works</button>}
    {result && !result.recognised && <p className="doc-type-note">This doesn't read like a Federal Register document, so none of
      the four types the model knows applies.</p>}
    {result?.recognised && result.low_confidence && <p className="doc-type-note">The model is unsure between types; check the
      document before relying on this label.</p>}
  </div>;
}
