import { useRef, useState, type FormEvent, type ReactNode } from 'react';
import { askQuestion } from '../api/documents';
import { ApiError, errorMessage } from '../api/request';
import { plural } from '../format';
import type { AnswerResponse, Citation, PageRef } from '../types';

type Props = {
  onOpen: (page: PageRef) => void;
  onError: (error: unknown) => void;
};

type State =
  | { status: 'idle' }
  | { status: 'asking' }
  | { status: 'done'; response: AnswerResponse }
  | { status: 'failed'; message: string };

const FALLBACK_NOTES: Record<string, string> = {
  not_configured: 'Written answers are not switched on here, so these are the sentences from your documents closest to your question.',
  rate_limited: 'The free answer service has reached its limit for now, so these are the sentences from your documents closest to your question.',
  model_error: 'The answer service did not respond, so these are the sentences from your documents closest to your question.',
  uncited: 'The written answer did not cite your documents, so it is not shown. These are the closest sentences from your documents instead.',
};

/** The answer as plain text, with each [n] turned into a button that opens the cited page. */
function AnswerText({ text, citations, onOpen }: { text: string; citations: Citation[]; onOpen: (page: PageRef) => void }) {
  const byNumber = new Map(citations.map(c => [c.number, c]));
  const parts: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(/\[(\d+)\]/g)) {
    const citation = byNumber.get(Number(match[1]));
    if (!citation) continue;
    parts.push(text.slice(last, match.index));
    parts.push(<button key={match.index} type="button" className="cite" onClick={() => onOpen(citation)}
      title={`${citation.filename}, page ${citation.page_number}`}
      aria-label={`Source ${citation.number}: ${citation.filename}, page ${citation.page_number}`}>{citation.number}</button>);
    last = (match.index ?? 0) + match[0].length;
  }
  parts.push(text.slice(last));
  return <p className="answer-text">{parts}</p>;
}

export default function AskPanel({ onOpen, onError }: Props) {
  const [question, setQuestion] = useState('');
  const [state, setState] = useState<State>({ status: 'idle' });
  const latest = useRef(0);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const q = question.trim();
    if (q.length < 3) return;
    const run = ++latest.current;
    setState({ status: 'asking' });
    try {
      const response = await askQuestion(q);
      if (run === latest.current) setState({ status: 'done', response });
    } catch (error) {
      if (run !== latest.current) return;
      setState({ status: 'failed', message: errorMessage(error) });
      // The daily limit and invalid questions are explained in the panel; anything else is reported too.
      if (!(error instanceof ApiError && (error.status === 422 || error.status === 429))) onError(error);
    }
  }

  const response = state.status === 'done' ? state.response : null;
  return <section className="search-panel ask-panel">
    <form className="search-form" onSubmit={submit}>
      <label htmlFor="document-question">Ask your documents</label>
      <div className="search-row">
        <input id="document-question" type="text" value={question} maxLength={500} autoComplete="off"
          placeholder="For example: when are comments due?" onChange={event => setQuestion(event.target.value)} />
        <button type="submit" className="primary" disabled={question.trim().length < 3 || state.status === 'asking'}>
          {state.status === 'asking' ? 'Answering…' : 'Ask'}</button>
      </div>
      <p className="ask-hint">Answers come only from your documents and cite the pages they use.</p>
    </form>
    {state.status === 'failed' && <p className="panel-note" role="alert">{state.message}</p>}
    {response && <div className="answer" aria-live="polite">
      {response.status === 'not_found' && <p className="answer-none">Your documents don’t seem to answer this. Try rephrasing, or search for words you expect on the page.</p>}
      {response.status !== 'not_found' && response.answer && <>
        <p className="answer-kind">{response.status === 'answered'
          ? <>Written by an AI model ({response.model}) from the passages below. Check the cited pages before relying on it.</>
          : <>Quoted from your documents. {FALLBACK_NOTES[response.fallback_reason ?? 'not_configured']}</>}</p>
        <AnswerText text={response.answer} citations={response.citations} onOpen={onOpen} />
        <ol className="hit-list sources">{response.citations.map(c => <li key={c.number}>
          <button type="button" className="hit-button" onClick={() => onOpen(c)}>
            <span className="hit-source"><span className="cite static">{c.number}</span> <strong>{c.filename}</strong> · Page {c.page_number}</span>
            <span className="hit-excerpt">{c.text.length > 420 ? `${c.text.slice(0, 420)}…` : c.text}</span>
          </button>
        </li>)}</ol>
      </>}
      <p className="ask-hint">{plural(response.questions_left_today, 'question')} left today.</p>
    </div>}
  </section>;
}
