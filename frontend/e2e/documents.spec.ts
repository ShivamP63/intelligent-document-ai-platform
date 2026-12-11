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
