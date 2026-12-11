import { useRef, useState, type FormEvent } from 'react';
import { searchDocuments } from '../api/documents';
import { errorMessage } from '../api/request';
import { plural } from '../format';
import type { SearchHit, SearchResponse } from '../types';

type Props = {
  onOpen: (hit: SearchHit) => void;
  onError: (error: unknown) => void;
};

type State =
  | { status: 'idle' }
  | { status: 'searching' }
  | { status: 'done'; query: string; response: SearchResponse; relaxed: boolean }
  | { status: 'failed'; message: string };

export default function SearchPanel({ onOpen, onError }: Props) {
  const [query, setQuery] = useState('');
  const [state, setState] = useState<State>({ status: 'idle' });
  const latest = useRef(0);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const q = query.trim();
    if (!q) return;
    const run = ++latest.current;
    setState({ status: 'searching' });
    try {
      let response = await searchDocuments(q, 'all');
      let relaxed = false;
      // Questions in plain language rarely contain every word of the answer; fall back to pages
      // that contain some of them, ranked, and say so.
      if (response.results.length === 0) {
        response = await searchDocuments(q, 'any');
        relaxed = response.results.length > 0;
      }
      if (run === latest.current) setState({ status: 'done', query: q, response, relaxed });
    } catch (error) {
      if (run !== latest.current) return;
      setState({ status: 'failed', message: errorMessage(error) });
      if (!(error instanceof Error && 'status' in error && error.status === 422)) onError(error);
    }
  }

  return <section className="search-panel">
    <form className="search-form" role="search" onSubmit={submit}>
      <label htmlFor="document-search">Search inside your documents</label>
      <div className="search-row">
        <input id="document-search" type="search" value={query} maxLength={200} autoComplete="off"
          placeholder='Words or a "quoted phrase"' onChange={event => setQuery(event.target.value)} />
        <button type="submit" className="primary" disabled={!query.trim() || state.status === 'searching'}>
          {state.status === 'searching' ? 'Searching…' : 'Search'}</button>
      </div>
    </form>
    {state.status === 'failed' && <p className="panel-note" role="alert">{state.message}</p>}
    {state.status === 'done' && <div className="search-results" aria-live="polite">
      <p className="search-summary">
        {state.response.results.length === 0
          ? <>No pages match “{state.query}”.</>
          : state.relaxed
            ? <>No page contains every word, so these {plural(state.response.results.length, 'page')} contain some of them, best match first.</>
            : <>{plural(state.response.results.length, 'page')} {state.response.results.length === 1 ? 'matches' : 'match'} every word.</>}
      </p>
      <ol className="hit-list">{state.response.results.map(hit => <li key={hit.chunk_id}>
        <button type="button" className="hit-button" onClick={() => onOpen(hit)}>
          <span className="hit-source"><strong>{hit.filename}</strong> · Page {hit.page_number}</span>
          <span className="hit-excerpt">{hit.excerpt.map((segment, n) => segment.match
            ? <mark key={n}>{segment.text}</mark>
            : <span key={n}>{segment.text}</span>)}</span>
        </button>
      </li>)}</ol>
    </div>}
  </section>;
}
