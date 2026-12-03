import { useEffect, useRef, useState, type DragEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { ApiError, errorText } from '../../api/client';
import {
  AGE_BANDS,
  createCase,
  createRun,
  deleteCase,
  getConfig,
  listPipelines,
  listPresets,
  listSlots,
  previewPlan,
  putInput,
  type PipelineSummary,
  type PlanRequest,
  type Sex,
} from '../../api/v1';
import { useAuth } from '../auth/AuthContext';
import {
  BATCH_ROLE,
  BATCH_ROLES,
  DEFAULT_BATCH_MAX_FILES,
  REFERENCE_MAX_LENGTH,
  addFiles,
  asNiftiGz,
  batchPipeline,
  correspondenceCsv,
  pendingRows,
  type BatchRow,
} from './batch';
import { EMPTY_ORIGIN, isValidOrigin, originOf, type OriginDraft } from './origin';
import { OriginField } from './OriginField';
import { buildAnalysisOptions, buildPlanRequest, defaultAnalysisKey, inputSetName } from './plan';
import { implementationOverrides, presetTitle } from './slots';

/** The default analysis of the batch's input set, and whether the server says it can run here. */
type DefaultAnalysis =
  | { status: 'loading' }
  | { status: 'unavailable' }
  | { status: 'ready'; pipeline: PipelineSummary; request: PlanRequest; title: string };

/** Upload answers that mean the file itself was refused: retrying the same file cannot help. */
const FILE_REFUSED = new Set([413, 415, 422]);

/**
 * Batch upload (card UPLOAD-01): several lesion masks already in MNI space, one case per file.
 *
 * Each file goes through the calls of the single-case wizard, one file after the other: create the
 * case, upload the mask (same server checks), then optionally start the deployment's default
 * analysis. A failure is shown on its row and does not stop the others; "Retry failed" sends only
 * the failed rows again and reuses a case that was already created.
 */
export function BatchUpload() {
  const { t } = useTranslation();
  const { api } = useAuth();
  const [rows, setRows] = useState<BatchRow[]>([]);
  const [maxFiles, setMaxFiles] = useState(DEFAULT_BATCH_MAX_FILES);
  const [dropped, setDropped] = useState(0);
  const [origin, setOrigin] = useState<OriginDraft>(EMPTY_ORIGIN);
  const [analysis, setAnalysis] = useState<DefaultAnalysis>({ status: 'loading' });
  const [launch, setLaunch] = useState(true);
  const [busy, setBusy] = useState(false);
  const [started, setStarted] = useState(false);
  const [dragging, setDragging] = useState(false);
  // Latest rows for the sequential loop, which outlives the render it started in.
  const rowsRef = useRef(rows);
  rowsRef.current = rows;

  useEffect(() => {
    let cancelled = false;
    getConfig(api)
      .then((config) => {
        if (!cancelled && config.batch_upload_max_files) setMaxFiles(config.batch_upload_max_files);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [api]);

  // The analysis the batch starts: the deployment's default for a lesion mask in MNI space, checked
  // once with the plan preview. When it cannot run, cases are still created, without runs.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const pipeline = batchPipeline(await listPipelines(api));
      if (!pipeline) return { status: 'unavailable' } as const;
      const [slots, presets] = await Promise.all([
        listSlots(api, pipeline.id, pipeline.version),
        listPresets(api, pipeline.id, pipeline.version).catch(() => []),
      ]);
      const options = buildAnalysisOptions(presets, inputSetName(pipeline, BATCH_ROLES), false);
      const key = defaultAnalysisKey(options);
      const preset = options.presets.find((option) => option.key === key)?.preset ?? null;
      const request = buildPlanRequest(key, options, {}, slots, BATCH_ROLES, implementationOverrides(slots, {}, preset));
      if (!request) return { status: 'unavailable' } as const;
      const preview = await previewPlan(api, pipeline.id, pipeline.version, request);
      if (!preview.feasible) return { status: 'unavailable' } as const;
      const title = preset ? presetTitle(t, preset) : t('cases.analysis.full');
      return { status: 'ready', pipeline, request, title } as const;
    })()
      .then((value) => {
        if (!cancelled) setAnalysis(value);
      })
      .catch(() => {
        if (!cancelled) setAnalysis({ status: 'unavailable' });
      });
    return () => {
      cancelled = true;
    };
  }, [api, t]);

  // Leaving the page stops the batch after the current request: warn while it runs.
  useEffect(() => {
    if (!busy) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [busy]);

  const canLaunch = analysis.status === 'ready';
  const willLaunch = launch && canLaunch;
  const pending = pendingRows(rows);
  const originOk = isValidOrigin(origin);
  const editable = !busy && !started;
  const referencesOk = rows.every((row) => row.status === 'invalid' || row.reference.trim() !== '');
  const canSubmit = !busy && pending.length > 0 && originOk && referencesOk && analysis.status !== 'loading';

  function add(files: FileList | File[] | null) {
    if (!files || !editable) return;
    const result = addFiles(rows, Array.from(files), maxFiles);
    setRows(result.rows);
    setDropped(result.dropped);
  }

  function update(key: string, change: Partial<BatchRow>) {
    setRows((previous) => {
      const next = previous.map((row) => (row.key === key ? { ...row, ...change } : row));
      rowsRef.current = next;
      return next;
    });
  }

  function remove(key: string) {
    setRows((previous) => previous.filter((row) => row.key !== key));
    setDropped(0);
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    add(event.dataTransfer.files);
  }

  /** One file: create its case, upload its mask, start its run; each step skipped when already done. */
  async function process(key: string) {
    const row = rowsRef.current.find((r) => r.key === key);
    if (!row) return;
    let { caseId } = row;
    try {
      if (!caseId) {
        update(key, { status: 'creating', error: '' });
        const created = await createCase(api, { sex: row.sex || null, age_band: row.ageBand || null });
        caseId = created.id;
        update(key, { caseId, caseLabel: `${created.subject_label} / ${created.session_label}` });
      }
      if (!row.uploaded) {
        update(key, { status: 'uploading', error: '' });
        try {
          await putInput(api, caseId, BATCH_ROLE, await asNiftiGz(row.file), originOf(origin));
        } catch (error) {
          // The file was refused: remove the empty case so that no case without input is left behind.
          if (error instanceof ApiError && FILE_REFUSED.has(error.status)) {
            await deleteCase(api, caseId).then(
              () => update(key, { caseId: null, caseLabel: null }),
              () => undefined,
            );
          }
          throw error;
        }
        update(key, { uploaded: true });
      }
      if (willLaunch && analysis.status === 'ready' && !row.runId) {
        update(key, { status: 'starting', error: '' });
        const { pipeline, request } = analysis;
        const run = await createRun(api, caseId, {
          pipeline_id: pipeline.id,
          pipeline_version: pipeline.version,
          input_roles: [...BATCH_ROLES],
          implementations: request.implementations ?? {},
          ...(request.preset ? { preset: request.preset } : {}),
        });
        update(key, { runId: run.id });
      }
      update(key, { status: 'done', error: '' });
    } catch (error) {
      update(key, { status: 'failed', error: errorText(error, t('cases.batch.failed')) });
    }
  }

  async function submit() {
    if (!canSubmit) return;
    const keys = pending.map((row) => row.key);
    setBusy(true);
    setStarted(true);
    for (const key of keys) update(key, { status: 'waiting', error: '' });
    try {
      // One file after the other: the uploads and runs of other users are not held back.
      for (const key of keys) await process(key);
    } finally {
      setBusy(false);
    }
  }

  function downloadCsv() {
    const header = [t('cases.batch.reference'), t('cases.batch.caseLabel'), t('cases.batch.caseId'), t('cases.batch.runId'), t('cases.batch.status')];
    const lines = rows.map((row) => [row.reference, row.caseLabel ?? '', row.caseId ?? '', row.runId ?? '', statusText(row)]);
    const blob = new Blob([correspondenceCsv(header, lines)], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = 'batch-cases.csv';
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
  }

  function statusText(row: BatchRow): string {
    if (row.status === 'invalid' && row.problem) return t(`cases.batch.problem.${row.problem}`);
    if (row.status === 'failed') return row.error;
    if (row.status === 'done') return row.runId ? t('cases.batch.state.runQueued') : t('cases.batch.state.caseCreated');
    return t(`cases.batch.state.${row.status}`);
  }

  const done = rows.filter((row) => row.status === 'done');
  const failed = rows.filter((row) => row.status === 'failed');
  const runs = rows.filter((row) => row.runId).length;
  const sent = rows.filter((row) => row.status !== 'ready' && row.status !== 'invalid').length;
  const finished = done.length + failed.length;

  return (
    <section className="card wizard batch-upload" aria-labelledby="batch-title">
      <div className="section-title">
        <h2 id="batch-title">{t('cases.batch.title')}</h2>
        <Link to="/cases">{t('cases.backToCases')}</Link>
      </div>
      <p className="hint">{t('cases.batch.intro', { max: maxFiles })}</p>
      <p className="hint">{t('cases.batch.privacy')}</p>

      {editable && (
        <div
          className={`drop-zone${dragging ? ' dragging' : ''}`}
          data-testid="batch-drop-zone"
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
        >
          <label className="file-row">
            <span>{t('cases.batch.files')}</span>
            <input
              type="file"
              multiple
              accept=".nii.gz,.nii"
              aria-label={t('cases.batch.files')}
              onChange={(event) => {
                add(event.target.files);
                event.target.value = '';
              }}
            />
          </label>
          <p className="hint">{t('cases.batch.dropHint', { max: maxFiles })}</p>
        </div>
      )}
      {dropped > 0 && (
        <p className="message" role="alert">
          {t('cases.batch.tooMany', { count: dropped, max: maxFiles })}
        </p>
      )}

      {rows.length > 0 && (
        <div className="table-wrap">
          <table className="batch-table">
            <thead>
              <tr>
                <th>#</th>
                <th>{t('cases.batch.reference')}</th>
                <th>{t('cases.batch.file')}</th>
                <th>{t('cases.sex.label')}</th>
                <th>{t('cases.ageBand')}</th>
                <th>{t('cases.batch.status')}</th>
                <th>{t('cases.batch.result')}</th>
                {editable && <th aria-label={t('cases.batch.remove')} />}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={row.key} data-testid={`batch-row-${index + 1}`} data-status={row.status}>
                  <td>{index + 1}</td>
                  <td>
                    <input
                      type="text"
                      value={row.reference}
                      maxLength={REFERENCE_MAX_LENGTH}
                      autoComplete="off"
                      disabled={!editable || row.status === 'invalid'}
                      aria-label={t('cases.batch.referenceOf', { n: index + 1 })}
                      aria-invalid={row.status !== 'invalid' && row.reference.trim() === ''}
                      onChange={(event) => update(row.key, { reference: event.target.value })}
                    />
                  </td>
                  <td className="batch-file">{row.file.name}</td>
                  <td>
                    <select
                      value={row.sex}
                      disabled={!editable || row.status === 'invalid'}
                      aria-label={t('cases.batch.sexOf', { n: index + 1 })}
                      onChange={(event) => update(row.key, { sex: event.target.value as '' | Sex })}
                    >
                      <option value="">{t('cases.wizard.notSpecified')}</option>
                      <option value="female">{t('cases.sex.female')}</option>
                      <option value="male">{t('cases.sex.male')}</option>
                    </select>
                  </td>
                  <td>
                    <select
                      value={row.ageBand}
                      disabled={!editable || row.status === 'invalid'}
                      aria-label={t('cases.batch.ageBandOf', { n: index + 1 })}
                      onChange={(event) => update(row.key, { ageBand: event.target.value })}
                    >
                      <option value="">{t('cases.wizard.notSpecified')}</option>
                      {AGE_BANDS.map((band) => (
                        <option key={band} value={band}>
                          {t('cases.wizard.ageBandOption', { band })}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td data-testid={`batch-status-${index + 1}`} role={row.status === 'failed' ? 'alert' : undefined}>
                    <span className={row.status === 'failed' || row.status === 'invalid' ? 'tag tag-warn' : 'tag'}>{statusText(row)}</span>
                  </td>
                  <td>
                    {row.runId ? (
                      <Link to={`/runs/${row.runId}`}>{row.caseLabel ?? t('cases.batch.openRun')}</Link>
                    ) : row.caseId ? (
                      <Link to={`/cases/${row.caseId}`}>{row.caseLabel ?? t('cases.batch.openCase')}</Link>
                    ) : null}
                  </td>
                  {editable && (
                    <td>
                      <button
                        type="button"
                        className="secondary small"
                        aria-label={t('cases.batch.removeOf', { n: index + 1 })}
                        onClick={() => remove(row.key)}
                      >
                        {t('cases.batch.remove')}
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > 0 && <p className="hint">{t('cases.batch.referenceHint')}</p>}

      <OriginField role={BATCH_ROLE} value={origin} disabled={!editable} onChange={setOrigin} />
      <p className="hint">{t('cases.batch.originHint')}</p>

      <fieldset className="wizard-fieldset" disabled={!editable}>
        <legend>{t('cases.batch.runLegend')}</legend>
        {analysis.status === 'loading' && <p className="hint">{t('cases.wizard.loading')}</p>}
        {analysis.status === 'unavailable' && (
          <p className="hint" data-testid="batch-no-analysis">
            {t('cases.batch.noAnalysis')}
          </p>
        )}
        {analysis.status === 'ready' && (
          <>
            <label className="radio-row">
              <input type="checkbox" checked={launch} onChange={(event) => setLaunch(event.target.checked)} />
              <span>
                <strong>{t('cases.batch.launch', { analysis: analysis.title })}</strong>
                <span className="hint block">{t('cases.batch.launchHint')}</span>
              </span>
            </label>
            {launch && (
              <p className="hint" data-testid="batch-queue-note">
                {t('cases.batch.queueNote')}
              </p>
            )}
          </>
        )}
      </fieldset>

      {(busy || finished > 0) && (
        <div className="batch-progress">
          <progress max={Math.max(sent, 1)} value={finished} aria-label={t('cases.batch.progress')} />
          <p className="hint" role="status" data-testid="batch-summary">
            {busy
              ? t('cases.batch.working', { done: finished, total: sent })
              : t('cases.batch.summary', { cases: done.length, runs, failed: failed.length })}
          </p>
          {!busy && runs > 0 && <p className="hint">{t('cases.batch.queueNote')}</p>}
        </div>
      )}

      <div className="wizard-actions">
        {!started && (
          <button type="button" disabled={!canSubmit} onClick={() => void submit()}>
            {busy
              ? t('cases.batch.sending')
              : willLaunch
                ? t('cases.batch.submitAndRun', { count: pending.length })
                : t('cases.batch.submit', { count: pending.length })}
          </button>
        )}
        {started && !busy && failed.length > 0 && (
          <button type="button" disabled={!canSubmit} onClick={() => void submit()}>
            {t('cases.batch.retry', { count: failed.length })}
          </button>
        )}
        {started && !busy && (
          <button type="button" className="secondary" onClick={downloadCsv}>
            {t('cases.batch.downloadCsv')}
          </button>
        )}
        {started && !busy && (
          <Link className="download" to="/cases">
            {t('cases.batch.toCases')}
          </Link>
        )}
      </div>
      {started && !busy && <p className="hint">{t('cases.batch.csvHint')}</p>}
    </section>
  );
}
