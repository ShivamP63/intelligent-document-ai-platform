import { useEffect, useRef, useState } from 'react';
import { getModelCard } from '../api/documents';
import { errorMessage, isAbort } from '../api/request';
import type { ModelCard } from '../types';

const percent = (value: number | null | undefined) => (value == null ? '–' : `${Math.round(value * 100)}%`);
const score = (value: number) => value.toFixed(2);
const monthRange = (published: string) => published.split(' to ').map(date =>
  new Date(`${date}T12:00:00Z`).toLocaleDateString(undefined, { month: 'short', year: 'numeric', timeZone: 'UTC' })).join(' – ');

export default function ModelCardDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [card, setCard] = useState<ModelCard | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
  }, [open]);

  useEffect(() => {
    if (!open || card) return;
    const controller = new AbortController();
    getModelCard(controller.signal).then(setCard).catch(e => { if (!isAbort(e)) setError(errorMessage(e)); });
    return () => controller.abort();
  }, [open, card]);

  return <dialog ref={dialog} className="model-dialog" aria-labelledby="model-title" onClose={onClose}
    onClick={event => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="model-card">
      <header className="model-head">
        <div>
          <p className="eyebrow">How document types are predicted</p>
          <h2 id="model-title">Document type classifier</h2>
        </div>
        <button type="button" className="dismiss" aria-label="Close" onClick={onClose}>×</button>
      </header>
      {!card && !error && <div className="page-skeleton" aria-label="Loading model details"><span /><span /><span /></div>}
      {error && <p className="panel-note">The model details could not be loaded. {error}</p>}
      {card && <ModelDetails card={card} />}
    </div>
  </dialog>;
}

function ModelDetails({ card }: { card: ModelCard }) {
  const { test, test_majority_class_baseline: baseline, test_confidence: conf, test_if_metadata_not_removed: leaky, test_pdf_path: pdf, recognition } = card.metrics;
  const others = recognition.other_documents;
  const othersFlagged = (others.outcomes['not recognised'] ?? 0) + (others.outcomes.uncertain ?? 0);
  const { train, validation, test: testSplit } = card.dataset.splits;
  const labels = test.confusion_matrix.labels;
  const name = (label: string) => card.labels[label] ?? label;

  return <>
    <p className="model-intro">
      Predicts which of four kinds of Federal Register document a PDF is: {Object.values(card.labels).join(', ')}.
      It learned from {(train.documents + validation.documents).toLocaleString()} public-domain documents published{' '}
      {monthRange(`${train.published.split(' to ')[0]} to ${validation.published.split(' to ')[1]}`)}, and was tested
      on {testSplit.documents.toLocaleString()} documents published afterwards ({monthRange(testSplit.published)}), which it never saw.
    </p>
    <p className="model-caveat">It knows only these four types. A document whose wording is unlike all of them is shown as
      <strong> not recognised</strong> instead of being given a label; borderline documents are marked <strong>uncertain</strong>.</p>

    <h3 className="model-section">Results on the test documents</h3>
    <div className="stat-row">
      <div className="stat"><span className="stat-value">{score(test.macro_f1)}</span><span className="stat-label">Macro F1</span></div>
      <div className="stat"><span className="stat-value">{percent(test.accuracy)}</span><span className="stat-label">Accuracy</span></div>
      <div className="stat muted"><span className="stat-value">{score(baseline.macro_f1)}</span>
        <span className="stat-label">Baseline macro F1 (always “{name(baseline.predicts)}”)</span></div>
    </div>

    <table className="metric-table">
      <caption className="visually-hidden">Precision, recall and F1 for each document type on the test documents</caption>
      <thead><tr><th scope="col">Document type</th><th scope="col">Precision</th><th scope="col">Recall</th><th scope="col">F1</th><th scope="col">Test documents</th></tr></thead>
      <tbody>{labels.map(label => {
        const row = test.per_class[label];
        return <tr key={label}><th scope="row">{name(label)}</th><td>{score(row.precision)}</td><td>{score(row.recall)}</td>
          <td>{score(row['f1-score'])}</td><td>{row.support}</td></tr>;
      })}</tbody>
    </table>

    <ConfusionMatrix labels={labels} matrix={test.confusion_matrix.matrix} name={name} />

    <h3 className="model-section">How it was checked</h3>
    <ul className="model-notes">
      <li><strong>No label leakage.</strong> Federal Register documents state their own type in publishing metadata (section
        headings, the “ACTION:” line, page headers). That text is removed before training and before every prediction, and
        training stops if any remains. Left in, the same model would score a macro F1 of {score(leaky.macro_f1)}.</li>
      <li><strong>Split by date.</strong> Settings were chosen on the {validation.documents} documents from {monthRange(validation.published)};
        the test documents were used once, for the figures above.</li>
      <li><strong>Confidence.</strong> {percent(conf.share_below_threshold)} of test predictions fell below {percent(conf.threshold)} confidence
        and are marked uncertain. Accuracy was {percent(conf.accuracy_at_or_above)} above that line and {percent(conf.accuracy_below)} below it.</li>
      <li><strong>Unfamiliar documents.</strong> A document counts as not recognised when its wording is less similar to the
        training documents than {percent(0.99)} of the validation documents were. That flagged {percent(recognition.test_documents_not_recognised)} of
        the real test documents, and {othersFlagged} of {others.documents} short hand-written documents of other kinds (an invoice, a letter,
        a recipe and so on) were flagged as not recognised or uncertain. That is a sanity check on obvious cases, not a measured rate.</li>
      {pdf?.documents ? <li><strong>Through the upload path.</strong> {pdf.documents} test documents were also run as PDFs through the same
        text extraction an upload uses: {percent(pdf.accuracy)} correct, and {percent(pdf.agreement_with_text_path)} gave the same answer as their plain text.</li> : null}
    </ul>
    <p className="model-meta">{card.version} · TF-IDF word and two-word features ({card.settings.features.toLocaleString()}) with
      logistic regression (C = {card.settings.C}) · scikit-learn {card.settings.scikit_learn} · trained {card.trained_at.slice(0, 10)}</p>
  </>;
}

function ConfusionMatrix({ labels, matrix, name }: { labels: string[]; matrix: number[][]; name: (l: string) => string }) {
  const rowTotals = matrix.map(row => row.reduce((a, b) => a + b, 0));
  return <figure className="confusion">
    <figcaption>Test documents by true type (rows) and predicted type (columns). Shading shows each row's share.</figcaption>
    <div className="confusion-scroll">
      <table>
        <thead><tr><th scope="col"><span className="visually-hidden">True type</span></th>
          {labels.map(label => <th scope="col" key={label}>{name(label)}</th>)}</tr></thead>
        <tbody>{matrix.map((row, r) => <tr key={labels[r]}>
          <th scope="row">{name(labels[r])}</th>
          {row.map((count, c) => {
            const share = rowTotals[r] ? count / rowTotals[r] : 0;
            return <td key={labels[c]} className={share > 0.55 ? 'strong' : undefined}
              style={{ background: `color-mix(in oklab, var(--matrix-high) ${Math.round(share * 100)}%, var(--matrix-low))` }}
              title={`${count} of ${rowTotals[r]} ${name(labels[r])} documents predicted as ${name(labels[c])} (${Math.round(share * 100)}%)`}>
              {count}
            </td>;
          })}
        </tr>)}</tbody>
      </table>
    </div>
  </figure>;
}
