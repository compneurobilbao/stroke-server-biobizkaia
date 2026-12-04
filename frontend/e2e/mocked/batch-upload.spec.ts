import { readFile } from 'node:fs/promises';
import { expect, test, type Page } from './fixtures';
import { installMockApi, type MockHandle } from './mockApi';

/**
 * Batch upload (card UPLOAD-01) against the mocked API. `installMockApi` answers everything but the
 * per-case calls, which this spec adds for several cases (c1, c2, ...): routes registered later take
 * precedence in Playwright, and anything else falls back to the shared mock. Synthetic bytes only.
 */
const gz = (name: string, content = 'synthetic') => ({ name, mimeType: 'application/gzip', buffer: Buffer.from(content) });
/** Content the mocked server refuses as not a NIfTI image. */
const BROKEN = 'not-a-nifti-image';
const NOW = '2026-12-01T10:00:00Z';

async function installBatchCases(page: Page, handle: MockHandle) {
  let next = 0;
  await page.route('**/api/v1/cases**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api/, '');
    const method = request.method();
    const reply = (body: unknown, status = 200) =>
      route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
    const record = () =>
      handle.requests.push({ method, path, body: request.postData(), contentType: request.headers()['content-type'] ?? '' });

    if (method === 'POST' && path === '/v1/cases') {
      record();
      next += 1;
      return reply({ id: `c${next}`, subject_label: `0000000000b${next}`, session_label: 'acute', created_at: NOW, updated_at: NOW }, 201);
    }
    const upload = /^\/v1\/cases\/(c\d+)\/inputs\/lesion_mni$/.exec(path);
    if (method === 'PUT' && upload) {
      record();
      if ((request.postData() ?? '').includes(BROKEN)) {
        return reply({ detail: 'The file is not a NIfTI image', code: 'invalid_input_file' }, 422);
      }
      return reply({ id: `in-${upload[1]}`, role: 'lesion_mni', artefact_type: 'lesion_mask_mni_any', created_at: NOW, origin: null }, 201);
    }
    const run = /^\/v1\/cases\/(c\d+)\/runs$/.exec(path);
    if (method === 'POST' && run) {
      record();
      const n = run[1].slice(1);
      return reply({ id: `r${n}`, case_id: run[1], pipeline_id: 'stroke-lnm', pipeline_version: '0.1.0', status: 'queued', created_at: NOW }, 201);
    }
    const remove = /^\/v1\/cases\/(c\d+)$/.exec(path);
    if (method === 'DELETE' && remove) {
      record();
      return route.fulfill({ status: 204 });
    }
    return route.fallback();
  });
}

test.describe('batch upload (mocked API)', () => {
  test('several masks become several cases with queued runs; a refused file does not stop the others', async ({ page }) => {
    const handle = await installMockApi(page);
    await installBatchCases(page, handle);

    await page.goto('/cases');
    await page.getByRole('link', { name: 'Batch upload' }).click();
    await expect(page.getByRole('heading', { name: 'Batch upload' })).toBeVisible();
    await expect(page.getByText('Start the default analysis for each case: Full plan')).toBeVisible();
    await expect(page.getByTestId('batch-queue-note')).toContainText('Runs are queued');

    await page
      .getByLabel('Lesion masks in MNI space (.nii.gz or .nii)')
      .setInputFiles([gz('mask-one.nii.gz'), gz('readme.txt'), gz('broken.nii.gz', BROKEN), gz('mask-three.nii.gz')]);
    await expect(page.getByTestId('batch-status-2')).toContainText('Not a .nii.gz or .nii file');
    await expect(page.getByLabel('Your reference, file 1')).toHaveValue('mask-one');
    await page.getByLabel('Your reference, file 4').fill('third');
    await page.getByLabel('Origin of the mask').selectOption('manual');

    await page.getByRole('button', { name: 'Create 3 cases and start their runs' }).click();
    await expect(page.getByTestId('batch-summary')).toContainText('Cases created: 2. Runs queued: 2. Failed: 1.');
    await expect(page.getByTestId('batch-status-1')).toContainText('Run queued');
    await expect(page.getByTestId('batch-status-3')).toContainText('The file is not a NIfTI image');
    await expect(page.getByTestId('batch-row-4').getByRole('link', { name: '0000000000b3 / acute' })).toHaveAttribute('href', '/runs/r3');

    const sent = (method: string, pattern: RegExp) =>
      handle.requests.filter((r) => r.method === method && pattern.test(r.path)).map((r) => r.path);
    expect(sent('POST', /^\/v1\/cases$/)).toHaveLength(3);
    expect(sent('PUT', /\/inputs\/lesion_mni$/)).toEqual(['/v1/cases/c1/inputs/lesion_mni', '/v1/cases/c2/inputs/lesion_mni', '/v1/cases/c3/inputs/lesion_mni']);
    expect(sent('DELETE', /^\/v1\/cases\/c\d+$/)).toEqual(['/v1/cases/c2']);
    expect(sent('POST', /\/runs$/)).toEqual(['/v1/cases/c1/runs', '/v1/cases/c3/runs']);
    const put = handle.requests.find((r) => r.method === 'PUT' && r.path === '/v1/cases/c1/inputs/lesion_mni');
    expect(put?.body).toContain('{"kind":"manual"}');
    const runBody = JSON.parse(handle.requests.find((r) => r.method === 'POST' && r.path === '/v1/cases/c1/runs')?.body ?? '{}');
    expect(runBody).toEqual({ pipeline_id: 'stroke-lnm', pipeline_version: '0.1.0', input_roles: ['lesion_mni'], implementations: {} });
    // Neither the local references nor the original file names reach the server.
    for (const name of ['third', 'mask-one', 'mask-three', 'broken.nii.gz']) {
      expect(handle.requests.some((r) => (r.body ?? '').includes(name)), name).toBe(false);
    }
    const puts = handle.requests.filter((r) => r.method === 'PUT');
    expect(puts.every((r) => (r.body ?? '').includes('filename="lesion_mask.nii.gz"'))).toBe(true);

    // Leaving before the list is saved asks first; dismissing keeps the page.
    page.once('dialog', (dialog) => void dialog.dismiss());
    await page.getByRole('link', { name: 'Go to cases' }).click();
    await expect(page).toHaveURL(/\/cases\/batch$/);

    // The correspondence list is built in the browser.
    const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Save the list (CSV)' }).click()]);
    expect(download.suggestedFilename()).toBe('batch-cases.csv');
    const csv = await readFile((await download.path()) ?? '', 'utf-8');
    expect(csv).toContain('Your reference,Case label,Case id,Run id,Status');
    expect(csv).toContain('mask-one,0000000000b1 / acute,c1,r1,Run queued');
    expect(csv).toContain('third,0000000000b3 / acute,c3,r3,Run queued');
    // The refused file is not offered for retry; with the list saved, leaving needs no confirmation.
    await expect(page.getByRole('button', { name: /Retry/ })).toHaveCount(0);
    await page.getByRole('link', { name: 'Go to cases' }).click();
    await expect(page).toHaveURL(/\/cases$/);
  });
});
