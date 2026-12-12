import { test, expect } from '@playwright/test';
import { PDFDocument, StandardFonts } from 'pdf-lib';

test('an account can upload, reopen, and read its PDF after signing in again', async ({ page }) => {
  const filename = 'browser-smoke-' + Date.now() + '.pdf';
  const pdf = await PDFDocument.create();
  const font = await pdf.embedFont(StandardFonts.Helvetica);
  const sheet = pdf.addPage([612, 792]);
  sheet.drawText('Portfolio browser smoke: selectable PDF text', {
    x: 70, y: 700, size: 13, font,
  });
  const buffer = Buffer.from(await pdf.save());

  const email = `reader-${Date.now()}@example.com`;
  const password = 'Local-test-password-42';
  await page.goto('/');
  await page.getByRole('button', { name: 'Create an account' }).click();
  await page.getByLabel('Email address').fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Create account', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Document workspace' })).toBeVisible();
  await page.locator('#pdf-file').setInputFiles({
    name: filename,
    mimeType: 'application/pdf',
    buffer,
  });
  await page.getByRole('button', { name: 'Upload & extract' }).click();
  await expect(page.getByRole('status')).toContainText('Uploaded ' + filename);
  await expect(page.locator('.page pre')).toContainText('Portfolio browser smoke');

  await page.getByRole('button', { name: 'Sign out' }).click();
  await page.getByLabel('Email address').fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.locator('.page pre')).toContainText('Portfolio browser smoke');
  await page.reload();
  await expect(page.getByRole('button', { name: new RegExp(filename) })).toBeVisible();
  await expect(page.locator('.page pre')).toContainText('Portfolio browser smoke');

  await expect(page.getByText(email)).toBeVisible();

  // The smoke PDF is too short to classify; the app says so instead of guessing.
  await page.getByRole('button', { name: 'Classify document' }).click();
  await expect(page.getByRole('alert')).toContainText('too little text to classify');
  await page.getByRole('button', { name: 'How this works' }).click();
  const card = page.getByRole('dialog', { name: 'Document type classifier' });
  await expect(card.getByText('Macro F1', { exact: true })).toBeVisible();
  await expect(card.getByRole('table').first()).toContainText('Presidential document');
  await card.getByRole('button', { name: 'Close' }).click();
  await expect(card).toBeHidden();

  // Search by meaning (the default) finds the page from a description that shares no words with it.
  const search = page.getByRole('search');
  await search.getByLabel('Search inside your documents').fill('words you can highlight in a file');
  await search.getByRole('button', { name: 'Search' }).click();
  await expect(page.getByText('closest in meaning first')).toBeVisible();
  await expect(page.locator('.hit-button').first()).toContainText(filename + ' · Page 1');

  // Exact words: a match of every word first, then a question with words the page lacks.
  await search.getByRole('radio', { name: 'Exact words' }).check();
  await search.getByLabel('Search inside your documents').fill('selectable text');
  await search.getByRole('button', { name: 'Search' }).click();
  await expect(page.getByText('1 page matches every word.')).toBeVisible();
  const hit = page.locator('.hit-button').first();
  await expect(hit).toContainText(filename + ' · Page 1');
  await expect(hit.locator('mark')).toHaveText(['selectable', 'text']);
  await search.getByLabel('Search inside your documents').fill('which pages have selectable images');
  await search.getByRole('button', { name: 'Search' }).click();
  await expect(page.getByText('No page contains every word')).toBeVisible();
  await hit.click();
  await expect(page.locator('.page.focused')).toContainText('Portfolio browser smoke');

  // Asking a question: the browser test's API has no answer model configured, so the answer quotes the
  // closest sentence and cites its page; the citation opens that page.
  await page.getByLabel('Ask your documents').fill('What kind of text does the smoke test PDF contain?');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();
  await expect(page.getByText('Quoted from your documents.')).toBeVisible();
  await expect(page.locator('.answer-text')).toContainText('Portfolio browser smoke');
  await expect(page.getByText('19 questions left today.')).toBeVisible();
  await page.getByRole('button', { name: `Source 1: ${filename}, page 1` }).click();
  await expect(page.locator('.page.focused')).toContainText('Portfolio browser smoke');

  await page.getByRole('button', { name: 'Delete', exact: true }).click();
  await page.getByRole('group', { name: 'Confirm delete' }).getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByRole('status')).toContainText('Deleted ' + filename);
  await expect(page.getByText('Your uploaded PDFs will appear here.')).toBeVisible();
  await page.reload();
  await expect(page.getByRole('button', { name: new RegExp(filename) })).toHaveCount(0);
});

test('a file that is not a PDF is rejected before upload', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Create an account' }).click();
  await page.getByLabel('Email address').fill(`reject-${Date.now()}@example.com`);
  await page.getByLabel('Password', { exact: true }).fill('Local-test-password-42');
  await page.getByRole('button', { name: 'Create account', exact: true }).click();
  await page.locator('#pdf-file').setInputFiles({ name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('hello') });
  await expect(page.getByRole('alert')).toContainText('notes.txt is not a PDF');
  await expect(page.getByRole('button', { name: 'Upload & extract' })).toBeDisabled();
});

test('several PDFs can be uploaded at once, with a bad one reported and the rest processed', async ({ page }) => {
  async function pdf(text: string) {
    const doc = await PDFDocument.create();
    const font = await doc.embedFont(StandardFonts.Helvetica);
    doc.addPage([612, 792]).drawText(text, { x: 70, y: 700, size: 13, font });
    return Buffer.from(await doc.save());
  }
  const stamp = Date.now();
  await page.goto('/');
  await page.getByRole('button', { name: 'Create an account' }).click();
  await page.getByLabel('Email address').fill(`batch-${stamp}@example.com`);
  await page.getByLabel('Password', { exact: true }).fill('Local-test-password-42');
  await page.getByRole('button', { name: 'Create account', exact: true }).click();

  await page.locator('#pdf-file').setInputFiles([
    { name: `first-${stamp}.pdf`, mimeType: 'application/pdf', buffer: await pdf('First batch document about harbour dredging') },
    { name: `second-${stamp}.pdf`, mimeType: 'application/pdf', buffer: await pdf('Second batch document about rail signalling') },
    // Passes the browser's checks (a .pdf name) but is not a PDF: the server rejects it, the others still go in.
    { name: `broken-${stamp}.pdf`, mimeType: 'application/pdf', buffer: Buffer.from('not really a pdf') },
  ]);
  await expect(page.locator('label[for="pdf-file"]')).toContainText('3 PDFs chosen');
  await page.getByRole('button', { name: 'Upload & extract' }).click();

  const list = page.getByRole('list', { name: 'Files in this upload' });
  await expect(page.getByRole('alert')).toContainText('Uploaded 2 documents.');
  await expect(page.getByRole('alert')).toContainText(`broken-${stamp}.pdf was not uploaded`);
  await expect(list.locator('.upload-item.failed')).toContainText(`broken-${stamp}.pdf`);
  await expect(list.locator('.upload-item.done')).toHaveCount(2);

  for (const name of [`first-${stamp}.pdf`, `second-${stamp}.pdf`]) {
    await expect(page.getByRole('button', { name: new RegExp(name) })).toBeVisible();
  }
  // Both are indexed in the background; their library chips clear when the jobs finish.
  await expect(page.locator('.library-panel .type-chip.pending')).toHaveCount(0, { timeout: 20_000 });
  await page.getByRole('button', { name: new RegExp(`first-${stamp}.pdf`) }).click();
  await expect(page.locator('.page pre')).toContainText('harbour dredging');
});
