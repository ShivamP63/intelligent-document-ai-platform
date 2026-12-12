import { useMemo, useState } from 'react';
import { fileSize, plural, uploadedAt } from '../format';
import { isProcessing, progressShare, type DocumentSummary } from '../types';

type Props = {
  documents: DocumentSummary[];
  loading: boolean;
  selectedId: string;
  onSelect: (id: string) => void;
};

export default function Library({ documents, loading, selectedId, onSelect }: Props) {
  const [query, setQuery] = useState('');
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? documents.filter(doc => doc.original_filename.toLowerCase().includes(q)) : documents;
  }, [documents, query]);

  return <section className="library-panel" aria-labelledby="library-title">
    <div className="panel-head">
      <h2 id="library-title">Library</h2>
      {!loading && <span className="count" aria-label={plural(documents.length, 'document')}>{documents.length}</span>}
    </div>
    {documents.length > 1 && <div className="library-filter">
      <label className="visually-hidden" htmlFor="library-search">Filter documents by name</label>
      <input id="library-search" type="search" placeholder="Filter by name" value={query} onChange={event => setQuery(event.target.value)} />
    </div>}
    {loading && documents.length === 0 && <ul className="doc-list" aria-label="Loading documents">
      {[0, 1, 2].map(n => <li key={n} className="doc-skeleton" aria-hidden="true"><span /><span /></li>)}
    </ul>}
    {!loading && documents.length === 0 && <p className="panel-note">Your uploaded PDFs will appear here.</p>}
    {documents.length > 0 && shown.length === 0 && <p className="panel-note">No documents match “{query.trim()}”.</p>}
    <ul className="doc-list">{shown.map(doc => <li key={doc.id}>
      <button className="doc-button" aria-pressed={selectedId === doc.id} onClick={() => onSelect(doc.id)}>
        <span className="file-symbol" aria-hidden="true"><span className="paper-icon" /></span>
        <span className="doc-info">
          <strong>{doc.original_filename}</strong>
          <small>{plural(doc.page_count, 'page')} · {fileSize(doc.size_bytes)}</small>
          <small className="doc-date">{uploadedAt(doc.created_at)}</small>
          {isProcessing(doc.processing) && <span className="type-chip small pending">{doc.processing?.status === 'queued' ? 'Waiting…' : progressShare(doc.processing) !== null ? `Indexing ${Math.round(progressShare(doc.processing)! * 100)}%` : 'Processing…'}</span>}
          {doc.processing?.status === 'failed' && <span className="type-chip small failed">Processing failed</span>}
          {doc.classification && <span className={`type-chip small${!doc.classification.recognised || doc.classification.low_confidence ? ' uncertain' : ''}`}>
            {doc.classification.recognised ? doc.classification.label_name : 'Not recognised'}
            {doc.classification.recognised && doc.classification.low_confidence && ' ?'}</span>}
        </span>
      </button>
    </li>)}</ul>
  </section>;
}
