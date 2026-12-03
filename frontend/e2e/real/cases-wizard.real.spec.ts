/**
 * Case wizard against the real Compose stack (card F0-31a).
 *
 * Nothing is mocked: the browser talks to the reverse proxy of the running stack (API, the
 * `pipelines` profile with the docker executor, step images built by CI, the `ci` implementation
 * profile). The inputs are the synthetic NIfTI files committed under `fixtures/data/`.
 *
 * - MNI-mask mode runs the real steps (lesion QC, tract disconnection, COGNET-STROKE, report)
 *   and the functional-disconnection stub to a finished run.
 * - CT mode runs the real normalisation step (ct-lesion-to-mni152) on a reference case that the
 *   workflow builds from a public head CT template (pipelines/stroke-lnm/ci/ct_reference.sh;
 *   downloaded in CI only, never committed) and then the same steps as above to a finished run.
 *   The synthetic CT under `fixtures/data/` is too coarse for that step (it is rejected), so it
 *   is not used here.
 *
 * Environment: PLAYWRIGHT_BASE_URL (config), E2E_USER_EMAIL, E2E_USER_PASSWORD (a researcher
 * created by scripts/e2e/real_stack.sh; never committed), E2E_CT_REFERENCE_DIR (directory with
 * ct.nii.gz and lesion_mask_native.nii.gz of the CT reference case).
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';

const fixture = (...parts: string[]) =>
  fileURLToPath(new URL(['..', '..', '..', 'fixtures', 'data', ...parts].join('/'), import.meta.url));

const MNI_MASK = fixture('mni_masks', 'lesion_left_medium.nii.gz');

function ctReference(): { ct: string; mask: string } {
  const dir = process.env.E2E_CT_REFERENCE_DIR;
  if (!dir) throw new Error('E2E_CT_REFERENCE_DIR must be set');
  return { ct: `${dir}/ct.nii.gz`, mask: `${dir}/lesion_mask_native.nii.gz` };
}

/** Upper bound for a run of the real steps; the test fails earlier as soon as the run fails. */
const RUN_TIMEOUT_MS = 12 * 60_000;
const TERMINAL = ['succeeded', 'failed', 'canceled'];

const RUN_STATE = 'section[aria-labelledby="run-title"] .section-title .run-badge';

function credentials(): { email: string; password: string } {
  const email = process.env.E2E_USER_EMAIL;
  const password = process.env.E2E_USER_PASSWORD;
  if (!email || !password) throw new Error('E2E_USER_EMAIL and E2E_USER_PASSWORD must be set');
  return { email, password };
}

async function signIn(page: Page) {
  const { email, password } = credentials();
  await page.goto('/login');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toBeVisible();
  await expect(page).not.toHaveURL(/\/login/);
}

async function openWizard(page: Page) {
  await page.goto('/cases/new');
  await expect(page.getByRole('heading', { name: 'New case' })).toBeVisible();
}

/** Mode "lesion mask already in MNI", through the first two wizard steps. */
async function uploadMniMask(page: Page) {
  await page.getByRole('radio', { name: /Lesion mask already in MNI/ }).check();
  await page.getByLabel('Sex (optional)').selectOption('female');
  await page.getByLabel('Age band (optional)').selectOption('60-64');
  await page.getByRole('button', { name: 'Next' }).click();
  await expect(page.getByLabel('CT scan (.nii.gz)')).toHaveCount(0);
  await page.getByLabel('Lesion mask in MNI space (.nii.gz)').setInputFiles(MNI_MASK);
  await page.getByRole('button', { name: 'Next' }).click();
}

/**
 * The analysis step (card F1-22): optionally pick an analysis by its title, wait until the live
 * preview says the plan can run, and go on to the implementations step.
 */
async function chooseAnalysis(page: Page, title?: RegExp) {
  await expect(page.getByRole('group', { name: 'Analysis' })).toBeVisible();
  if (title) await page.getByRole('radio', { name: title }).check();
  await expect(page.getByTestId('plan-summary')).toContainText('can run', { timeout: 30_000 });
  await page.getByRole('button', { name: 'Next' }).click();
}

/** Default implementation of every slot that applies in MNI-mask mode with the `ci` profile. */
async function expectCiDefaults(page: Page) {
  const choice = (title: string) => page.getByRole('combobox', { name: title, exact: true });
  await expect(choice('Lesion intake and QC')).toHaveValue('lesion-qc');
  await expect(choice('Functional disconnection')).toHaveValue('fdisconnection-stub');
  await expect(choice('Tract-wise structural disconnection')).toHaveValue('lnm-tracts');
  await expect(choice('COGNET-STROKE cognitive profile')).toHaveValue('cognet-stroke');
  await expect(choice('Research report')).toHaveValue('research-report');
  // A slot that does not apply to the mode is not part of the plan and gets no selector.
  await expect(page.locator('[data-slot="normalisation"]')).toHaveCount(0);
}

/** Clicks Start and returns the body of the run-creation request (the page then shows the run). */
async function startRun(page: Page) {
  const bodies: Record<string, unknown>[] = [];
  page.on('request', (r) => {
    if (r.method() === 'POST' && /\/api\/v1\/cases\/[^/]+\/runs$/.test(r.url())) {
      bodies.push(r.postDataJSON() as Record<string, unknown>);
    }
  });
  await page.getByRole('button', { name: 'Create case and start run' }).click();
  // Creating the case, uploading and creating the run is quick; fail early with what the page says.
  await expect(page, 'the wizard moves to the run page').toHaveURL(/\/runs\/[0-9a-f-]{36}$/, { timeout: 60_000 });
  expect(bodies).toHaveLength(1);
  return bodies[0];
}

/** Waits for a terminal run state (failing early with the server's message) and checks it succeeded. */
async function waitForRunSuccess(page: Page) {
  await expect(page.getByRole('heading', { name: 'Run', exact: true })).toBeVisible();
  await expect
    .poll(async () => (await page.locator(RUN_STATE).getAttribute('data-state')) ?? '', {
      timeout: RUN_TIMEOUT_MS,
      intervals: [3_000],
      message: 'the run reaches a terminal state',
    })
    .toMatch(new RegExp(`^(${TERMINAL.join('|')})$`));
  const state = await page.locator(RUN_STATE).getAttribute('data-state');
  const details = (await page.locator('section[aria-labelledby="run-title"] dd').allInnerTexts()).join(' | ');
  expect(state, `run ended as ${state}; details: ${details}`).toBe('succeeded');
}

const timeline = (page: Page) => page.getByRole('list', { name: 'Step timeline' });

async function expectStepsSucceeded(page: Page, mode: 'mni' | 'ct' = 'mni') {
  const slot = (name: string) => timeline(page).locator(`[data-slot="${name}"]`);
  if (mode === 'ct') {
    await expect(slot('normalisation')).toHaveAttribute('data-state', 'succeeded');
    await expect(slot('normalisation')).toContainText('ct-lesion-to-mni152');
    await expect(slot('normalisation')).not.toContainText('(stub)');
  } else {
    await expect(slot('normalisation')).toHaveAttribute('data-state', 'skipped');
  }
  for (const name of ['lesion-intake', 'functional-disconnection', 'tract-disconnection', 'cognet-profile', 'report']) {
    await expect(slot(name), `slot ${name}`).toHaveAttribute('data-state', 'succeeded');
  }
  await expect(slot('lesion-intake')).toContainText('lesion-qc');
  await expect(slot('functional-disconnection')).toContainText('fdisconnection-stub');
  await expect(slot('functional-disconnection')).toContainText('(stub)');
  await expect(slot('tract-disconnection')).toContainText('lnm-tracts');
  await expect(slot('cognet-profile')).toContainText('cognet-stroke');
  await expect(page.getByRole('button', { name: 'Cancel run' })).toHaveCount(0);
}

async function expectOutputs(page: Page, mode: 'mni' | 'ct' = 'mni') {
  const artefacts = page.locator('section', { has: page.getByRole('heading', { name: 'Artefacts' }) });
  if (mode === 'ct') {
    await expect(artefacts.getByRole('row', { name: /ct_mni/ }).first()).toBeVisible();
    await expect(artefacts.getByRole('row', { name: /lesion_mask_mni/ }).first()).toBeVisible();
  }
  await expect(artefacts.getByRole('row', { name: /tract_disconnection/ })).toBeVisible();
  await expect(artefacts.getByRole('row', { name: /fdisconnection_map/ })).toContainText('synthetic');
  await expect(artefacts.getByRole('row', { name: /report_pdf/ })).toBeVisible();
}

async function expectPdfDownload(page: Page) {
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('button', { name: 'Download PDF report' }).first().click(),
  ]);
  const bytes = readFileSync(await download.path());
  expect(bytes.length).toBeGreaterThan(1_000);
  expect(bytes.subarray(0, 5).toString('latin1')).toBe('%PDF-');
}

/**
 * Opens the read-only viewer on the finished run (card F0-32): the lesion mask and the
 * functional-disconnection stub map are downloaded with the session token and drawn by NiiVue
 * in the real browser. MNI-mask mode has no CT in MNI space, so there is no background and the
 * page says so. Requests to other origins would mean a CDN asset: none are allowed.
 */
async function expectViewer(page: Page, mode: 'mni' | 'ct' = 'mni') {
  const baseOrigin = new URL(page.url()).origin;
  const external: string[] = [];
  page.on('request', (request) => {
    const url = request.url();
    if (!/^(data|blob):/.test(url) && new URL(url).origin !== baseOrigin) external.push(url);
  });
  await page.getByRole('link', { name: 'View images' }).click();
  await expect(page).toHaveURL(/\/runs\/[0-9a-f-]{36}\/view$/);
  const viewer = page.locator('.viewer-layout');
  await expect(viewer).toHaveAttribute('data-state', 'ready', { timeout: 60_000 });
  if (mode === 'ct') {
    // the registered CT of the normalisation step is the background
    await expect(viewer).toHaveAttribute('data-layers', 'template,lesion,disconnection');
    await expect(page.getByTestId('no-template')).toHaveCount(0);
  } else {
    await expect(viewer).toHaveAttribute('data-layers', 'lesion,disconnection');
    await expect(page.getByTestId('no-template')).toBeVisible();
  }
  await expect(page.getByRole('group', { name: /Disconnection map/ })).toContainText('synthetic');
  const box = await page.getByRole('img', { name: /Three-plane view/ }).boundingBox();
  expect(box?.width ?? 0).toBeGreaterThan(200);
  expect(external, 'requests to other origins').toEqual([]);
}

test.describe.configure({ mode: 'serial' });

test.describe('case creation wizard (real stack)', () => {
  test.beforeEach(async ({ page }) => {
    await signIn(page);
  });

  test('lesion mask already in MNI: real steps and the stub run to success', async ({ page }) => {
    test.setTimeout(RUN_TIMEOUT_MS + 120_000);
    await openWizard(page);
    await uploadMniMask(page);
    // The default preset (`full`) is preselected: its plan equals the full plan of earlier versions.
    await expect(page.getByRole('radio', { name: /Full lesion network analysis/ })).toBeChecked();
    await chooseAnalysis(page);
    await expectCiDefaults(page);

    const body = await startRun(page);
    // The preset is named; only choices that differ from the deployment default are sent.
    expect(body).toMatchObject({
      pipeline_id: 'stroke-lnm',
      input_roles: ['lesion_mni'],
      implementations: {},
      preset: { id: 'full' },
    });
    expect(body).not.toHaveProperty('targets');

    await waitForRunSuccess(page);
    await expectStepsSucceeded(page);
    await expect(timeline(page).locator('[data-slot="report"]')).toContainText('deployment default');
    await expect(page.getByText('No report yet.')).toHaveCount(0);
    await expectOutputs(page);
    await expectPdfDownload(page);

    // The log of the real lesion-QC step is readable through the API.
    await timeline(page).locator('[data-slot="lesion-intake"]').getByRole('button', { name: 'Show log' }).click();
    await expect(page.getByLabel(/^Log of lesion-intake/)).toBeVisible();

    await expectViewer(page);
  });

  test('lesion mask already in MNI: a non-default report implementation is sent and run', async ({ page }) => {
    test.setTimeout(RUN_TIMEOUT_MS + 120_000);
    await openWizard(page);
    await uploadMniMask(page);
    await chooseAnalysis(page);
    await expectCiDefaults(page);
    await page.getByRole('combobox', { name: 'Research report', exact: true }).selectOption('research-report-es');

    const body = await startRun(page);
    expect(body).toMatchObject({
      pipeline_id: 'stroke-lnm',
      input_roles: ['lesion_mni'],
      implementations: { report: 'research-report-es' },
    });

    await waitForRunSuccess(page);
    await expectStepsSucceeded(page);
    const report = timeline(page).locator('[data-slot="report"]');
    await expect(report).toContainText('research-report-es');
    await expect(report).toContainText('chosen by you');
    await expectPdfDownload(page);
  });

  test('CT and lesion mask: the real normalisation step and the rest run to success', async ({ page }) => {
    test.setTimeout(RUN_TIMEOUT_MS + 120_000);
    const { ct, mask } = ctReference();
    await openWizard(page);
    // CT mode is the default; the age band is bound to the normalisation parameter
    await page.getByLabel('Age band (optional)').selectOption('60-64');
    await page.getByRole('button', { name: 'Next' }).click();
    await page.getByLabel('CT scan (.nii.gz)').setInputFiles(ct);
    await page.getByLabel('Lesion mask on the CT (.nii.gz)').setInputFiles(mask);
    await page.getByRole('button', { name: 'Next' }).click();
    await chooseAnalysis(page);

    const normalisation = page.locator('[data-slot="normalisation"]');
    await expect(normalisation).not.toHaveAttribute('data-state', 'unavailable');
    await expect(page.getByRole('combobox', { name: 'CT lesion to MNI152', exact: true })).toHaveValue(
      'ct-lesion-to-mni152',
    );
    await expect(page.getByRole('combobox', { name: 'Lesion intake and QC', exact: true })).toHaveValue('lesion-qc');
    await expect(page.getByRole('alert').filter({ hasText: 'Why this plan cannot run' })).toHaveCount(0);

    const body = await startRun(page);
    expect(body).toMatchObject({
      pipeline_id: 'stroke-lnm',
      input_roles: expect.arrayContaining(['ct', 'lesion_native']),
      implementations: {},
    });

    await waitForRunSuccess(page);
    await expectStepsSucceeded(page, 'ct');
    await expectOutputs(page, 'ct');
    await expectPdfDownload(page);
    await expectViewer(page, 'ct');
  });

  test('lesion mask already in MNI: the QC-and-report preset runs only its plan', async ({ page }) => {
    test.setTimeout(RUN_TIMEOUT_MS + 120_000);
    await openWizard(page);
    await uploadMniMask(page);
    await page.getByRole('radio', { name: /Lesion QC and report/ }).check();
    // The preview names what is in the plan and what is left out.
    const row = (slot: string) => page.locator(`.plan-slot[data-slot="${slot}"]`);
    await expect(row('lesion-intake')).toHaveAttribute('data-plan-state', 'target');
    await expect(row('report')).toHaveAttribute('data-plan-state', 'target');
    for (const slot of ['functional-disconnection', 'tract-disconnection', 'cognet-profile']) {
      await expect(row(slot), `slot ${slot}`).toHaveAttribute('data-plan-state', 'not_requested');
    }
    await expect(row('normalisation')).toHaveAttribute('data-plan-state', 'condition_false');
    await chooseAnalysis(page);

    // Only the planned slots get a selector.
    await expect(page.getByRole('combobox', { name: 'Research report', exact: true })).toHaveValue('research-report');
    await expect(page.locator('[data-slot="tract-disconnection"]')).toHaveCount(0);

    const body = await startRun(page);
    expect(body).toMatchObject({ preset: { id: 'lesion-qc-report' }, input_roles: ['lesion_mni'], implementations: {} });

    await waitForRunSuccess(page);
    await expect(page.getByTestId('run-plan')).toContainText('Preset lesion-qc-report');
    const slot = (name: string) => timeline(page).locator(`[data-slot="${name}"]`);
    await expect(slot('lesion-intake')).toHaveAttribute('data-state', 'succeeded');
    await expect(slot('report')).toHaveAttribute('data-state', 'succeeded');
    // Slots outside the plan are collapsed, never attempted and never failed.
    await expect(page.getByTestId('not-requested')).toContainText('Not part of this plan (3)');
    for (const name of ['functional-disconnection', 'tract-disconnection', 'cognet-profile']) {
      await expect(page.getByTestId('not-requested').locator(`[data-slot="${name}"]`)).toHaveAttribute(
        'data-state',
        'skipped',
      );
    }
    await expectPdfDownload(page);
  });

  test('lesion mask already in MNI: a custom plan adds the upstream slot and stops at the requested output', async ({
    page,
  }) => {
    // Free mode is enabled in this stack (DEPLOYMENT_PROFILE=on-premise, see scripts/e2e/real_stack.sh).
    test.setTimeout(RUN_TIMEOUT_MS + 120_000);
    await openWizard(page);
    await uploadMniMask(page);
    await page.getByRole('radio', { name: /Custom/ }).check();
    await expect(page.getByRole('button', { name: 'Next' })).toBeDisabled();
    await page.getByRole('combobox', { name: 'Tract-wise structural disconnection: request' }).selectOption('required');

    const row = (slot: string) => page.locator(`.plan-slot[data-slot="${slot}"]`);
    await expect(row('tract-disconnection')).toHaveAttribute('data-plan-state', 'target');
    // The lesion intake is added because the tract disconnection reads its output.
    await expect(row('lesion-intake')).toHaveAttribute('data-plan-state', 'upstream');
    for (const slot of ['report', 'functional-disconnection', 'cognet-profile']) {
      await expect(row(slot), `slot ${slot}`).toHaveAttribute('data-plan-state', 'not_requested');
    }
    await chooseAnalysis(page);

    const body = await startRun(page);
    expect(body).toMatchObject({
      pipeline_id: 'stroke-lnm',
      input_roles: ['lesion_mni'],
      implementations: {},
      targets: { required: ['tract-disconnection'], if_available: [] },
    });
    expect(body).not.toHaveProperty('preset');

    await waitForRunSuccess(page);
    const plan = page.getByTestId('run-plan');
    await expect(plan).toContainText('Custom plan');
    await expect(plan).toContainText('tract-disconnection.tract_disconnection');
    const slot = (name: string) => timeline(page).locator(`[data-slot="${name}"]`);
    await expect(slot('lesion-intake')).toHaveAttribute('data-state', 'succeeded');
    await expect(slot('lesion-intake')).toContainText('Added by the plan');
    await expect(slot('tract-disconnection')).toHaveAttribute('data-state', 'succeeded');
    await expect(slot('report')).toHaveAttribute('data-state', 'skipped');
    const artefacts = page.locator('section', { has: page.getByRole('heading', { name: 'Artefacts' }) });
    await expect(artefacts.getByRole('row', { name: /tract_disconnection/ })).toBeVisible();
    // No report was requested.
    await expect(page.getByText('No report yet.')).toBeVisible();
  });

  test('lesion mask already in MNI: a declared external-tool origin reaches the run page and report.json', async ({
    page,
  }) => {
    // Card F1-24. The origin is declared by the user and never verified: it travels from the
    // wizard through input_files.origin and the 1.2 run provenance into the report step.
    test.setTimeout(RUN_TIMEOUT_MS + 120_000);
    const tool = 'example-segmenter';
    const version = '2.1.0';
    await openWizard(page);
    await page.getByRole('radio', { name: /Lesion mask already in MNI/ }).check();
    await page.getByRole('button', { name: 'Next' }).click();
    await page.getByLabel('Lesion mask in MNI space (.nii.gz)').setInputFiles(MNI_MASK);
    await expect(page.getByText(/shown on the run page and in the report as declared by the user/)).toBeVisible();
    await page.getByLabel('Origin of the mask').selectOption('external-tool');
    await page.getByLabel('Tool name').fill(tool);
    await page.getByLabel('Tool version').fill(version);
    await page.getByRole('button', { name: 'Next' }).click();
    // The QC-and-report preset keeps the run short; the report step still gets the 1.2 record.
    await page.getByRole('radio', { name: /Lesion QC and report/ }).check();
    await chooseAnalysis(page);
    await startRun(page);

    await waitForRunSuccess(page);
    const origin = page.getByTestId('origin-lesion_mni');
    await expect(origin).toContainText('Declared by the user');
    await expect(origin).toContainText(`external tool ${tool} ${version}`);

    // report.json is the canonical content of the report: it lists the declared origin.
    const token = await page.evaluate(() => window.localStorage.getItem('neuroimagen_access_token'));
    const runId = /\/runs\/([0-9a-f-]{36})$/.exec(page.url())?.[1];
    expect(runId).toBeTruthy();
    const headers = { Authorization: `Bearer ${token}` };
    const artifacts = (await (await page.request.get(`/api/v1/runs/${runId}/artifacts`, { headers })).json()) as Array<{
      id: string;
      port: string;
    }>;
    const reportJson = artifacts.find((a) => a.port === 'report_json');
    expect(reportJson, 'the report step produced report_json').toBeDefined();
    const download = await page.request.get(`/api/v1/runs/${runId}/artifacts/${reportJson?.id}/download`, { headers });
    expect(download.ok()).toBe(true);
    const report = (await download.json()) as {
      declared_origins?: Array<{ name: string; origin: { kind: string; tool?: string; version?: string } }>;
      notes?: string[];
    };
    expect(report.declared_origins).toEqual([
      expect.objectContaining({ name: 'lesion_mni', origin: { kind: 'external-tool', tool, version } }),
    ]);
    expect(report.notes).toContain('input_origin_declared_by_user');

    // The run provenance (contract 1.3 since CITE-01: it carries the platform citation) carries the same declaration.
    const provenance = (await (await page.request.get(`/api/v1/runs/${runId}/provenance`, { headers })).json()) as {
      contract_version: string;
      inputs: Array<{ name: string; origin?: unknown }>;
    };
    expect(provenance.contract_version).toBe('1.3');
    expect(provenance.inputs.find((i) => i.name === 'lesion_mni')?.origin).toEqual({
      kind: 'external-tool',
      tool,
      version,
    });

    // Card F1-22c / F1-24: run again on the same case, with no new upload. The inputs cannot change
    // after the first run (so neither can the declared origin), and one run of a case is active at a time.
    const caseId = /\/cases\/([0-9a-f-]{36})$/.exec((await page.getByRole('link', { name: 'Open case' }).getAttribute('href')) ?? '')?.[1];
    expect(caseId).toBeTruthy();
    const refused = await page.request.patch(`/api/v1/cases/${caseId}/inputs/lesion_mni`, {
      headers,
      data: { origin: null },
    });
    expect(refused.status()).toBe(409);
    expect(((await refused.json()) as { code: string }).code).toBe('case_has_runs');

    const uploads: string[] = [];
    page.on('request', (r) => {
      if (r.method() === 'PUT' || (r.method() === 'POST' && /\/api\/v1\/cases$/.test(r.url()))) uploads.push(r.url());
    });
    await page.getByRole('button', { name: 'Run again with the same plan' }).click();
    await expect(page.getByRole('heading', { name: 'New run on this case' })).toBeVisible();
    await expect(page.getByLabel('Lesion mask in MNI space (.nii.gz)')).toHaveCount(0);
    await chooseAnalysis(page);
    await startRun(page);
    expect(uploads, 'nothing is uploaded and no case is created').toEqual([]);

    const second = /\/runs\/([0-9a-f-]{36})$/.exec(page.url())?.[1];
    expect(second).toBeTruthy();
    expect(second).not.toBe(runId);
    const runs = (await (await page.request.get(`/api/v1/cases/${caseId}/runs`, { headers })).json()) as Array<{ id: string }>;
    expect(runs.map((r) => r.id).sort()).toEqual([runId, second].sort());
    // While it is active, running again on the case is not offered.
    await expect(page.getByRole('button', { name: 'Run again with the same plan' })).toBeDisabled();
  });
});
