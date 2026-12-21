import { useCallback, useEffect, useRef, useState } from 'react';
import Brand from './Brand';
import Library from './components/Library';
import Reader from './components/Reader';
import UploadPanel from './components/UploadPanel';
import ModelCardDialog from './components/ModelCardDialog';
import SearchPanel from './components/SearchPanel';
import AskPanel from './components/AskPanel';
import { classifyDocument, deleteDocument, getAccount, listDocuments, processDocument, uploadDocument } from './api/documents';
import { isHostedDemo } from './api/demo';
import { ApiError, errorMessage, isAbort } from './api/request';
import { plural } from './format';
import { isProcessing, type DocumentSummary, type PageRef } from './types';

type Feedback = { text: string; error?: boolean };

export default function Workspace({ onSignOut }: { onSignOut: (reason?: string) => void }) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState('');
  const [email, setEmail] = useState('');
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const uploadedInBatch = useRef<DocumentSummary[]>([]);
  const [showModel, setShowModel] = useState(false);
  const [focus, setFocus] = useState<{ id: string; page: number; at: number } | null>(null);
  const selected = documents.find(doc => doc.id === selectedId);

  const reportError = useCallback((error: unknown) => {
    if (error instanceof ApiError && error.status === 401 && !isHostedDemo) {
      onSignOut('Your session has expired. Sign in again to open your library.');
      return;
    }
    setFeedback({ text: errorMessage(error), error: true });
  }, [onSignOut]);

  useEffect(() => {
    const controller = new AbortController();
    listDocuments(controller.signal)
      .then(items => {
        setDocuments(items);
        setSelectedId(id => id || items[0]?.id || '');
      })
      .catch(error => { if (!isAbort(error)) reportError(error); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    getAccount(controller.signal)
      .then(account => setEmail(account?.email ?? ''))
      .catch(() => { /* the library request reports problems; the email is optional */ });
    return () => controller.abort();
  }, [reportError]);

  // While any document is being processed in the background, refresh the library until it is done.
  const pending = documents.some(doc => isProcessing(doc.processing));
  useEffect(() => {
    if (!pending || isHostedDemo) return;
    const controller = new AbortController();
    const timer = setInterval(() => {
      listDocuments(controller.signal)
        .then(items => setDocuments(current => {
          const fresh = new Map(items.map(item => [item.id, item]));
          return current.map(item => fresh.get(item.id) ?? item);
        }))
        .catch(error => { if (!isAbort(error)) reportError(error); });
    }, 1500);
    return () => { clearInterval(timer); controller.abort(); };
  }, [pending, reportError]);

  useEffect(() => {
    document.title = selected ? `${selected.original_filename} · Document AI` : 'Document AI · Document workspace';
  }, [selected]);

  /** Uploads one file of a batch; returns null on success or the reason it failed. */
  async function upload(file: File): Promise<string | null> {
    setFeedback(null);
    try {
      const doc = await uploadDocument(file);
      uploadedInBatch.current.push(doc);
      setDocuments(items => [doc, ...items.filter(item => item.id !== doc.id)]);
      setSelectedId(doc.id);
      return null;
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) reportError(error);
      return errorMessage(error);
    }
  }

  function uploadsFinished(uploaded: number, failed: { name: string; message: string }[]) {
    const docs = uploadedInBatch.current;
    uploadedInBatch.current = [];
    const indexing = docs.some(doc => isProcessing(doc.processing));
    if (failed.length) {
      const which = failed.length === 1 ? `${failed[0].name} was not uploaded: ${failed[0].message}` : `${failed.length} files were not uploaded (see the list above).`;
      setFeedback({ text: (uploaded ? `Uploaded ${plural(uploaded, 'document')}. ` : '') + which, error: true });
    } else if (docs.length === 1) {
      setFeedback({ text: `Uploaded ${docs[0].original_filename} — extracted ${plural(docs[0].page_count, 'page')}.`
        + (indexing ? ' Indexing it for search now.' : '') });
    } else if (docs.length > 1) {
      const pages = docs.reduce((sum, doc) => sum + doc.page_count, 0);
      setFeedback({ text: `Uploaded ${plural(docs.length, 'document')} — extracted ${plural(pages, 'page')}.`
        + (indexing ? ' Indexing them for search now, one after another.' : '') });
    }
  }

  async function remove(doc: DocumentSummary) {
    try {
      await deleteDocument(doc.id);
      const index = documents.findIndex(item => item.id === doc.id);
      const rest = documents.filter(item => item.id !== doc.id);
      setDocuments(rest);
      setSelectedId(rest[Math.min(index, rest.length - 1)]?.id ?? '');
      setFeedback({ text: `Deleted ${doc.original_filename}.` });
    } catch (error) {
      reportError(error);
    }
  }

  function openHit(hit: PageRef) {
    setSelectedId(hit.document_id);
    setFocus({ id: hit.document_id, page: hit.page_number, at: Date.now() });
  }

  async function reprocess(doc: DocumentSummary) {
    try {
      const processing = await processDocument(doc.id);
      setDocuments(items => items.map(item => (item.id === doc.id ? { ...item, processing } : item)));
    } catch (error) {
      reportError(error);
    }
  }

  async function classify(doc: DocumentSummary) {
    try {
      const classification = await classifyDocument(doc.id);
      setDocuments(items => items.map(item => (item.id === doc.id ? { ...item, classification } : item)));
    } catch (error) {
      reportError(error);
    }
  }

  return <>
    <header className="app-bar">
      <div className="wrap bar-inner">
        <Brand />
        <div className="account">
          {isHostedDemo
            ? <span className="demo-badge">Browser-only demo</span>
            : <>
                {email && <span className="account-email" title={email}>{email}</span>}
                <button className="quiet-button" type="button" onClick={() => onSignOut()}>Sign out</button>
              </>}
        </div>
      </div>
    </header>
    <main className="wrap workspace">
      <header className="workspace-heading"><div><h1>Document workspace</h1>
      <p className="intro">Upload a PDF to read its text page by page{isHostedDemo ? '.' : ', see what type of document it is, search inside your documents and ask them questions.'}</p></div><span className="workspace-count">{documents.length} {documents.length === 1 ? 'document' : 'documents'}</span></header>
      {isHostedDemo && <p className="local-note"><strong>Browser-only workspace.</strong> Files and extracted text stay in this browser.</p>}
      <UploadPanel onUpload={upload} onFinished={uploadsFinished} onInvalid={text => setFeedback({ text, error: true })} />
      {feedback && <div className={`feedback ${feedback.error ? 'error' : 'success'}`} role={feedback.error ? 'alert' : 'status'}>
        <span>{feedback.text}</span>
        <button type="button" className="dismiss" aria-label="Dismiss message" onClick={() => setFeedback(null)}>×</button>
      </div>}
      <div className="research-layout">
        <Library documents={documents} loading={loading} selectedId={selectedId} onSelect={setSelectedId} />
        <div className="research-main">
          {!isHostedDemo && documents.length > 0 && <div className="research-tools">
            <AskPanel onOpen={openHit} onError={reportError} />
            <SearchPanel onOpen={openHit} onError={reportError} />
          </div>}
          <Reader document={selected} focusPage={focus?.id === selectedId ? focus : null} onDelete={remove} onError={reportError}
            onClassify={isHostedDemo ? undefined : classify} onProcess={isHostedDemo ? undefined : reprocess} onShowModel={isHostedDemo ? undefined : () => setShowModel(true)} />
        </div>
      </div>
      {!isHostedDemo && <ModelCardDialog open={showModel} onClose={() => setShowModel(false)} />}
    </main>
  </>;
}
