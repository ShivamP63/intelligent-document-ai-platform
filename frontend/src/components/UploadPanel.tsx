import { useRef, useState, type DragEvent, type FormEvent } from 'react';

const MAX_BYTES = 10 * 1024 * 1024;
export const MAX_FILES = 10;

type ItemState = 'waiting' | 'uploading' | 'done' | 'failed';
type Item = { file: File; state: ItemState; message?: string };

type Props = {
  /** Uploads one file; resolves to null on success or a message saying why it failed. */
  onUpload: (file: File) => Promise<string | null>;
  /** Called once a batch has finished, with how many files were uploaded and which failed. */
  onFinished: (uploaded: number, failed: { name: string; message: string }[]) => void;
  onInvalid: (message: string) => void;
};

/** Checks what the browser can know before sending the file; the server re-checks everything. */
function problemWith(file: File) {
  if (!file.name.toLowerCase().endsWith('.pdf')) return `${file.name} is not a PDF. Choose a .pdf file.`;
  if (file.size === 0) return `${file.name} is empty.`;
  if (file.size > MAX_BYTES) return `${file.name} is larger than 10 MB.`;
  return '';
}

const STATE_TEXT: Record<ItemState, string> = { waiting: 'Waiting', uploading: 'Extracting…', done: 'Uploaded', failed: 'Failed' };

export default function UploadPanel({ onUpload, onFinished, onInvalid }: Props) {
  const [items, setItems] = useState<Item[]>([]);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const chosen = items.filter(item => item.state === 'waiting');

  function choose(files: File[]) {
    const problems = files.map(problemWith).filter(Boolean);
    let valid = files.filter(file => !problemWith(file));
    if (valid.length > MAX_FILES) {
      problems.push(`Choose up to ${MAX_FILES} PDFs at a time; the first ${MAX_FILES} are kept.`);
      valid = valid.slice(0, MAX_FILES);
    }
    if (problems.length) onInvalid(problems.join(' '));
    setItems(valid.map(file => ({ file, state: 'waiting' })));
    if (!valid.length && input.current) input.current.value = '';
  }

  function update(index: number, change: Partial<Item>) {
    setItems(current => current.map((item, i) => (i === index ? { ...item, ...change } : item)));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!chosen.length || busy) return;
    setBusy(true);
    const failed: { name: string; message: string }[] = [];
    let uploaded = 0;
    // One at a time: each upload is extracted on the server before it answers, and the queue then
    // indexes the documents in the background in the order they arrived.
    for (const [index, item] of items.entries()) {
      if (item.state !== 'waiting') continue;
      update(index, { state: 'uploading' });
      const message = await onUpload(item.file);
      if (message === null) {
        uploaded += 1;
        update(index, { state: 'done' });
      } else {
        failed.push({ name: item.file.name, message });
        update(index, { state: 'failed', message });
      }
    }
    setBusy(false);
    if (input.current) input.current.value = '';
    onFinished(uploaded, failed);
    // Keep failures on screen; clear the list when everything worked.
    if (!failed.length) setItems([]);
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    if (!busy) choose(Array.from(event.dataTransfer.files));
  }

  const label = chosen.length > 1 ? `${chosen.length} PDFs chosen` : chosen[0]?.file.name ?? 'Choose PDFs';
  const showList = items.length > 1 || items.some(item => item.state === 'failed');

  return <section className={`upload-panel${dragging ? ' dragging' : ''}`} aria-labelledby="upload-title"
    onDragOver={event => { event.preventDefault(); if (!busy) setDragging(true); }}
    onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget as Node)) setDragging(false); }}
    onDrop={drop}>
    <div className="upload-label">
      <span className="upload-icon" aria-hidden="true">↑</span>
      <div>
        <h2 id="upload-title">Upload documents</h2>
        <p id="upload-hint">Drop text-based PDFs here or choose up to {MAX_FILES} · each up to 10 MB and 50 pages</p>
      </div>
    </div>
    <form className="upload-form" onSubmit={submit}>
      <div className="file-choice">
        <input ref={input} id="pdf-file" type="file" accept=".pdf,application/pdf" multiple aria-describedby="upload-hint"
          required disabled={busy} onChange={event => choose(Array.from(event.target.files ?? []))} />
        <label htmlFor="pdf-file"><span className="paper-icon" aria-hidden="true" /><span>{label}</span></label>
      </div>
      <button className="primary" type="submit" disabled={!chosen.length || busy} aria-busy={busy}>
        {busy ? <><span className="spinner" aria-hidden="true" />Extracting…</> : 'Upload & extract'}
      </button>
    </form>
    {showList && <ul className="upload-list" aria-label="Files in this upload" aria-live="polite">
      {items.map((item, index) => <li key={`${item.file.name}-${index}`} className={`upload-item ${item.state}`}>
        <span className="upload-name">{item.file.name}</span>
        <span className="upload-state">{item.state === 'uploading' && <span className="spinner" aria-hidden="true" />}
          {STATE_TEXT[item.state]}{item.message ? `: ${item.message}` : ''}</span>
      </li>)}
    </ul>}
  </section>;
}
