import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { App } from '../../App';
import { jsonResponse, makePreset, makeRun, mockApi, type Call } from '../../test/casesMock';
import { TOKEN_KEY } from '../auth/AuthContext';

const user = () => userEvent.setup({ applyAccept: false });
const mask = (name: string) => new File(['synthetic'], name, { type: 'application/gzip' });
const calls = (all: Call[], method: string, path: string) => all.filter((c) => c.method === method && c.path === path);
const FILES_LABEL = 'Lesion masks in MNI space (.nii.gz or .nii)';

/** Server stand-in for several cases: `POST /v1/cases` hands out c1, c2, ...; uploads and runs answer per case. */
function batchRoutes(options: { refuseUploadOf?: string; failCreateOnce?: boolean } = {}) {
  let next = 0;
  let createFailures = options.failCreateOnce ? 1 : 0;
  const routes: Record<string, (init: RequestInit | undefined) => Response> = {
    'POST /v1/cases': () => {
      if (createFailures > 0) {
        createFailures -= 1;
        return jsonResponse({ detail: 'Temporary failure', code: 'case_creation_failed' }, 500);
      }
      next += 1;
      return jsonResponse(
        { id: `c${next}`, subject_label: `0000000000a${next}`, session_label: 'acute', created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z' },
        201,
      );
    },
  };
  for (let n = 1; n <= 6; n += 1) {
    routes[`PUT /v1/cases/c${n}/inputs/lesion_mni`] = (init) => {
      const sent = (init?.body as FormData).get('file') as File;
      if (sent.name === options.refuseUploadOf) {
        return jsonResponse({ detail: 'The file is not a NIfTI image', code: 'invalid_input_file' }, 422);
      }
      return jsonResponse({ id: `i${n}`, role: 'lesion_mni', artefact_type: 'lesion_mask_mni_any', created_at: '2026-12-01T10:00:00Z' }, 201);
    };
    routes[`POST /v1/cases/c${n}/runs`] = () => jsonResponse(makeRun({ id: `r${n}`, case_id: `c${n}`, status: 'queued' }), 201);
    routes[`DELETE /v1/cases/c${n}`] = () => new Response(null, { status: 204 });
  }
  return routes;
}

function renderBatch() {
  window.localStorage.setItem(TOKEN_KEY, 'jwt-123');
  return render(
    <MemoryRouter initialEntries={['/cases/batch']}>
      <App />
    </MemoryRouter>,
  );
}

async function ready() {
  await screen.findByRole('heading', { name: 'Batch upload' });
  await screen.findByText(/Start the default analysis for each case/);
}

beforeEach(() => window.localStorage.clear());
afterEach(() => window.localStorage.clear());

// Several files go through several requests each: more than the default 5 s on a busy runner.
describe('batch upload', { timeout: 20_000 }, () => {
  it('creates one case per file, starts the default analysis and keeps going after a refused file', async () => {
    const { calls: all } = mockApi({
      presets: [makePreset('lab-default', { title: 'Disconnection analysis', is_default: true })],
      routes: batchRoutes({ refuseUploadOf: 'broken.nii.gz' }),
    });
    renderBatch();
    await ready();
    expect(screen.getByText('Start the default analysis for each case: Disconnection analysis')).toBeInTheDocument();
    expect(screen.getByTestId('batch-queue-note')).toHaveTextContent('Runs are queued');

    await user().upload(screen.getByLabelText(FILES_LABEL), [
      mask('lesion-a.nii.gz'),
      mask('notes.txt'),
      mask('broken.nii.gz'),
      mask('lesion-c.nii.gz'),
    ]);
    expect(screen.getByTestId('batch-status-2')).toHaveTextContent('Not a .nii.gz or .nii file');
    expect(screen.getByLabelText('Your reference, file 1')).toHaveValue('lesion-a');
    await userEvent.clear(screen.getByLabelText('Your reference, file 1'));
    await userEvent.type(screen.getByLabelText('Your reference, file 1'), 'first');
    await userEvent.selectOptions(screen.getByLabelText('Sex (optional), file 4'), 'female');
    await userEvent.selectOptions(screen.getByLabelText('Age band (optional), file 4'), '70-74');

    await userEvent.click(screen.getByRole('button', { name: 'Create 3 cases and start their runs' }));
    await waitFor(() => expect(screen.getByTestId('batch-summary')).toHaveTextContent('Cases created: 2. Runs queued: 2. Failed: 1.'));

    expect(screen.getByTestId('batch-row-1')).toHaveAttribute('data-status', 'done');
    expect(screen.getByTestId('batch-status-1')).toHaveTextContent('Run queued');
    expect(screen.getByTestId('batch-status-3')).toHaveTextContent('The file is not a NIfTI image');
    expect(screen.getByTestId('batch-row-2')).toHaveAttribute('data-status', 'invalid');
    expect(within(screen.getByTestId('batch-row-1')).getByRole('link', { name: '0000000000a1 / acute' })).toHaveAttribute('href', '/runs/r1');

    // Three cases were created; the one whose file was refused is deleted again, so no empty case is left.
    const created = calls(all, 'POST', '/v1/cases');
    expect(created.map((c) => JSON.parse(String(c.body)))).toEqual([
      { sex: null, age_band: null },
      { sex: null, age_band: null },
      { sex: 'female', age_band: '70-74' },
    ]);
    expect(calls(all, 'DELETE', '/v1/cases/c2')).toHaveLength(1);
    expect(all.filter((c) => c.method === 'POST' && c.path.endsWith('/runs')).map((c) => c.path)).toEqual([
      '/v1/cases/c1/runs',
      '/v1/cases/c3/runs',
    ]);
    expect(JSON.parse(String(calls(all, 'POST', '/v1/cases/c1/runs')[0].body))).toEqual({
      pipeline_id: 'stroke-lnm',
      pipeline_version: '0.1.0',
      input_roles: ['lesion_mni'],
      implementations: {},
      preset: { id: 'lab-default', version: '1.0.0' },
    });
    // The local reference is never sent; JSON bodies carry no file name.
    for (const call of all) {
      if (typeof call.body === 'string') {
        expect(call.body).not.toContain('first');
        expect(call.body).not.toContain('lesion-');
      }
    }
    expect(screen.getByRole('button', { name: 'Retry 1 failed file' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Save the list (CSV)' })).toBeEnabled();
  });

  it('retries only the failed files and reuses what was already done', async () => {
    const { calls: all } = mockApi({ routes: batchRoutes({ failCreateOnce: true }) });
    renderBatch();
    await ready();
    await user().upload(screen.getByLabelText(FILES_LABEL), [mask('a.nii.gz'), mask('b.nii.gz')]);
    await userEvent.click(screen.getByRole('button', { name: 'Create 2 cases and start their runs' }));
    await waitFor(() => expect(screen.getByTestId('batch-summary')).toHaveTextContent('Cases created: 1. Runs queued: 1. Failed: 1.'));
    expect(screen.getByTestId('batch-status-1')).toHaveTextContent('Temporary failure');

    await userEvent.click(screen.getByRole('button', { name: 'Retry 1 failed file' }));
    await waitFor(() => expect(screen.getByTestId('batch-summary')).toHaveTextContent('Cases created: 2. Runs queued: 2. Failed: 0.'));
    expect(calls(all, 'POST', '/v1/cases')).toHaveLength(3);
    expect(all.filter((c) => c.method === 'PUT')).toHaveLength(2);
    expect(all.filter((c) => c.method === 'POST' && c.path.endsWith('/runs'))).toHaveLength(2);
  });

  it('only creates the cases when the run option is unchecked', async () => {
    const { calls: all } = mockApi({ routes: batchRoutes() });
    renderBatch();
    await ready();
    await userEvent.click(screen.getByRole('checkbox', { name: /Start the default analysis/ }));
    expect(screen.queryByTestId('batch-queue-note')).not.toBeInTheDocument();
    await user().upload(screen.getByLabelText(FILES_LABEL), [mask('a.nii.gz')]);
    await userEvent.click(screen.getByRole('button', { name: 'Create 1 case' }));
    await waitFor(() => expect(screen.getByTestId('batch-summary')).toHaveTextContent('Cases created: 1. Runs queued: 0.'));
    expect(screen.getByTestId('batch-status-1')).toHaveTextContent('Case created');
    expect(all.filter((c) => c.path.endsWith('/runs'))).toHaveLength(0);
  });

  it('accepts at most the configured number of files', async () => {
    mockApi({ config: { batch_upload_max_files: 2 }, routes: batchRoutes() });
    renderBatch();
    await ready();
    await waitFor(() => expect(screen.getByText(/up to 2 files per batch/)).toBeInTheDocument());
    await user().upload(screen.getByLabelText(FILES_LABEL), [mask('a.nii.gz'), mask('b.nii.gz'), mask('c.nii.gz')]);
    expect(screen.getByRole('alert')).toHaveTextContent('1 file was not added: a batch holds at most 2 files.');
    expect(screen.getAllByRole('row')).toHaveLength(3); // header + 2 files
  });

  it('creates cases without runs when no pipeline accepts a lesion mask in MNI space', async () => {
    const { calls: all } = mockApi({ pipelines: [], routes: batchRoutes() });
    renderBatch();
    await screen.findByTestId('batch-no-analysis');
    await user().upload(screen.getByLabelText(FILES_LABEL), [mask('a.nii.gz')]);
    await userEvent.click(screen.getByRole('button', { name: 'Create 1 case' }));
    await waitFor(() => expect(screen.getByTestId('batch-status-1')).toHaveTextContent('Case created'));
    expect(all.filter((c) => c.path.endsWith('/runs'))).toHaveLength(0);
  });

  it('is reachable from the cases page', async () => {
    mockApi({ routes: batchRoutes() });
    window.localStorage.setItem(TOKEN_KEY, 'jwt-123');
    render(
      <MemoryRouter initialEntries={['/cases']}>
        <App />
      </MemoryRouter>,
    );
    await userEvent.click(await screen.findByRole('link', { name: 'Batch upload' }));
    await screen.findByRole('heading', { name: 'Batch upload' });
  });
});
