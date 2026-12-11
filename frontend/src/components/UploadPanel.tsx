import { useRef, useState, type DragEvent, type FormEvent } from 'react';

const MAX_BYTES = 10 * 1024 * 1024;

type Props = {
  uploading: boolean;
  onUpload: (file: File) => Promise<boolean>;
  onInvalid: (message: string) => void;
};

/** Checks what the browser can know before sending the file; the server re-checks everything. */
function problemWith(file: File) {
  if (!file.name.toLowerCase().endsWith('.pdf')) return `${file.name} is not a PDF. Choose a .pdf file.`;
  if (file.size === 0) return `${file.name} is empty.`;
  if (file.size > MAX_BYTES) return `${file.name} is larger than 10 MB.`;
  return '';
}

export default function UploadPanel({ uploading, onUpload, onInvalid }: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  function choose(next: File | null) {
    if (next) {
      const problem = problemWith(next);
      if (problem) {
        onInvalid(problem);
        next = null;
      }
    }
    setFile(next);
    if (!next && input.current) input.current.value = '';
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || uploading) return;
    if (await onUpload(file)) choose(null);
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    if (!uploading) choose(event.dataTransfer.files[0] ?? null);
  }

  return <section className={`upload-panel${dragging ? ' dragging' : ''}`} aria-labelledby="upload-title"
    onDragOver={event => { event.preventDefault(); if (!uploading) setDragging(true); }}
    onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget as Node)) setDragging(false); }}
    onDrop={drop}>
    <div className="upload-label">
      <span className="upload-icon" aria-hidden="true">↑</span>
      <div>
        <h2 id="upload-title">Upload a document</h2>
        <p id="upload-hint">Drop a text-based PDF here or choose one · up to 10 MB and 50 pages</p>
      </div>
    </div>
    <form className="upload-form" onSubmit={submit}>
      <div className="file-choice">
        <input ref={input} id="pdf-file" type="file" accept=".pdf,application/pdf" aria-describedby="upload-hint"
          required disabled={uploading} onChange={event => choose(event.target.files?.[0] ?? null)} />
        <label htmlFor="pdf-file"><span className="paper-icon" aria-hidden="true" /><span>{file ? file.name : 'Choose PDF'}</span></label>
      </div>
      <button className="primary" type="submit" disabled={!file || uploading} aria-busy={uploading}>
        {uploading ? <><span className="spinner" aria-hidden="true" />Extracting…</> : 'Upload & extract'}
      </button>
    </form>
  </section>;
}
