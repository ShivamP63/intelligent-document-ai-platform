import { useCallback, useEffect, useState } from 'react';
import Brand from './Brand';
import Library from './components/Library';
import Reader from './components/Reader';
import UploadPanel from './components/UploadPanel';
import ModelCardDialog from './components/ModelCardDialog';
import SearchPanel from './components/SearchPanel';
import { classifyDocument, deleteDocument, getAccount, listDocuments, uploadDocument } from './api/documents';
import { isHostedDemo } from './api/demo';
import { ApiError, errorMessage, isAbort } from './api/request';
import { plural } from './format';
import type { DocumentSummary, SearchHit } from './types';

type Feedback = { text: string; error?: boolean };

export default function Workspace({ onSignOut }: { onSignOut: (reason?: string) => void }) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState('');
  const [email, setEmail] = useState('');
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [uploading, setUploading] = useState(false);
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

  useEffect(() => {
    document.title = selected ? `${selected.original_filename} · Document AI` : 'Document AI · Document workspace';
  }, [selected]);

  async function upload(file: File) {
    setUploading(true);
    setFeedback(null);
    try {
      const doc = await uploadDocument(file);
      setDocuments(items => [doc, ...items.filter(item => item.id !== doc.id)]);
      setSelectedId(doc.id);
      setFeedback({ text: `Uploaded ${doc.original_filename} — extracted ${plural(doc.page_count, 'page')}.` });
      return true;
    } catch (error) {
      reportError(error);
      return false;
    } finally {
      setUploading(false);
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

  function openHit(hit: SearchHit) {
    setSelectedId(hit.document_id);
    setFocus({ id: hit.document_id, page: hit.page_number, at: Date.now() });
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
      <h1>Document workspace</h1>
      <p className="intro">Upload a PDF to read its text page by page{isHostedDemo ? '.' : ', see what type of document it is and search inside your documents.'}</p>
      {isHostedDemo && <p className="local-note"><strong>Browser-only workspace.</strong> Files and extracted text stay in this browser.</p>}
      <UploadPanel uploading={uploading} onUpload={upload} onInvalid={text => setFeedback({ text, error: true })} />
      {feedback && <div className={`feedback ${feedback.error ? 'error' : 'success'}`} role={feedback.error ? 'alert' : 'status'}>
        <span>{feedback.text}</span>
        <button type="button" className="dismiss" aria-label="Dismiss message" onClick={() => setFeedback(null)}>×</button>
      </div>}
      {!isHostedDemo && documents.length > 0 && <SearchPanel onOpen={openHit} onError={reportError} />}
      <div className="workspace-grid">
        <Library documents={documents} loading={loading} selectedId={selectedId} onSelect={setSelectedId} />
        <Reader document={selected} focusPage={focus?.id === selectedId ? focus : null} onDelete={remove} onError={reportError}
          onClassify={isHostedDemo ? undefined : classify} onShowModel={isHostedDemo ? undefined : () => setShowModel(true)} />
      </div>
      {!isHostedDemo && <ModelCardDialog open={showModel} onClose={() => setShowModel(false)} />}
    </main>
  </>;
}
