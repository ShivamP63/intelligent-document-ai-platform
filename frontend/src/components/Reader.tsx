import { useEffect, useRef, useState } from 'react';
import { getPages } from '../api/documents';
import { errorMessage, isAbort } from '../api/request';
import { fileSize, plural, uploadedAt } from '../format';
import { isProcessing, processingStage, progressShare, type DocumentPage, type DocumentSummary } from '../types';

type Props = {
  document: DocumentSummary | undefined;
  onDelete: (doc: DocumentSummary) => Promise<void>;
  onError: (error: unknown) => void;
  /** Absent in the browser-only demo, which has no classifier. */
  onClassify?: (doc: DocumentSummary) => Promise<void>;
  onShowModel?: () => void;
  onProcess?: (doc: DocumentSummary) => Promise<void>;
  /** A page to scroll to once this document's pages have loaded (from a search result). */
  focusPage?: { page: number; at: number } | null;
};

// Pages are stored with the id they belong to, so a slow response for one document can
// never be shown under another, and the reader never shows a stale page list.
type Loaded = { id: string; pages: DocumentPage[] } | { id: string; error: string };

export default function Reader({ document: doc, onDelete, onError, onClassify, onShowModel, onProcess, focusPage }: Props) {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [copied, setCopied] = useState(0);
  const [classifying, setClassifying] = useState(false);
  const content = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLElement>(null);

  // Scroll to a page. The reader may be its own scroll box (if styled so) or part of the window;
  // scroll whichever one actually scrolls, rather than scrollIntoView, which moves both.
  function showPage(number: number) {
    const box = content.current;
    const target = box?.querySelector<HTMLElement>(`#page-${number}`);
    if (!box || !target) return;
    if (box.scrollHeight > box.clientHeight + 1) {
      const top = box.scrollTop + target.getBoundingClientRect().top - box.getBoundingClientRect().top - 12;
      box.scrollTo?.({ top, behavior: 'smooth' });
      const rect = panel.current?.getBoundingClientRect();
      if (rect && (rect.top < 0 || rect.top > window.innerHeight * 0.4)) {
        window.scrollTo?.({ top: window.scrollY + rect.top - 16, behavior: 'smooth' });
      }
    } else {
      window.scrollTo?.({ top: window.scrollY + target.getBoundingClientRect().top - 16, behavior: 'smooth' });
    }
  }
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

  const pagesReady = loaded?.id === id && 'pages' in loaded;
  const [highlighted, setHighlighted] = useState(0);
  useEffect(() => {
    if (!focusPage || !pagesReady) return;
    showPage(focusPage.page);
    setHighlighted(focusPage.page);
    const timer = setTimeout(() => setHighlighted(0), 2500);
    return () => clearTimeout(timer);
  }, [focusPage, pagesReady]);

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

  return <section className="reader-panel" aria-labelledby="reader-title" ref={panel}>
    <div className="panel-head">
      <h2 id="reader-title">Extracted pages</h2>
      {pages.length > 1 && <label className="page-jump">
        <span className="visually-hidden">Go to page</span>
        <select value="" onChange={event => {
          showPage(Number(event.target.value));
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
      {onClassify && <DocumentType doc={doc} classifying={classifying} onClassify={classify} onShowModel={onShowModel}
        onProcess={onProcess ? () => onProcess(doc) : undefined} />}
      {!current && <div className="page-skeleton" aria-label="Loading pages"><span /><span /><span /></div>}
      {current && 'error' in current && <p className="panel-note">The pages could not be loaded. {current.error}</p>}
      {pages.map(page => <article className={`page${highlighted === page.page_number ? ' focused' : ''}`} id={`page-${page.page_number}`} key={page.page_number}>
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

function DocumentType({ doc, classifying, onClassify, onShowModel, onProcess }: {
  doc: DocumentSummary; classifying: boolean; onClassify: () => void; onShowModel?: () => void; onProcess?: () => void;
}) {
  const job = doc.processing;
  if (isProcessing(job)) {
    return <div className="doc-type" aria-live="polite">
      <span className="doc-type-label">Document type</span>
      <span className="doc-type-value"><span className="type-chip pending">Processing…</span>
        <span className="type-confidence">{processingStage(job!)}</span></span>
      {progressShare(job) !== null && <progress className="job-progress" max={1} value={progressShare(job)!}
        aria-label="Indexing progress">{Math.round(progressShare(job)! * 100)}%</progress>}
    </div>;
  }
  if (job?.status === 'failed') {
    return <div className="doc-type failed-state" role="alert">
      <span className="doc-type-label">Document type</span>
      <span className="doc-type-value"><span className="type-chip failed">Processing failed</span>
        <span className="type-confidence">Tried {job.attempts} times. The text is saved; search and the document type may be missing or out of date.</span></span>
      {onProcess && <button type="button" className="quiet-button" onClick={onProcess}>Try again</button>}
    </div>;
  }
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
