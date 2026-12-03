import type { PipelineSummary, Sex } from '../../api/v1';
import { inputSetName } from './plan';

/**
 * Helpers of the batch upload (card UPLOAD-01): several lesion masks in MNI space at once, one
 * case per file, through the same calls as the single-case wizard (create, upload, run).
 *
 * The file name and the local reference the user types never leave the browser: the server stores
 * only its own generated label (docs/data-model.md sections 11 and 12: no file name, no
 * researcher pseudonym). The reference exists so that the
 * user can match the generated labels to their files, on screen and in a CSV saved locally.
 */

/** The only input role of a batch: one lesion mask already in MNI space per case. */
export const BATCH_ROLE = 'lesion_mni';
export const BATCH_ROLES: readonly string[] = [BATCH_ROLE];

/** Used when `GET /config` does not say (an older server); the server default is the same. */
export const DEFAULT_BATCH_MAX_FILES = 20;

/** Longest local reference accepted in the table. */
export const REFERENCE_MAX_LENGTH = 64;

export type BatchProblem = 'extension' | 'empty' | 'duplicate' | 'noCompression';

export type BatchStatus = 'ready' | 'invalid' | 'waiting' | 'creating' | 'uploading' | 'starting' | 'done' | 'failed';

export interface BatchRow {
  /** Stable key of the row (not the file name alone: two folders may hold the same name). */
  key: string;
  file: File;
  /** Local reference, defaulting to the file name without extension; never sent to the server. */
  reference: string;
  sex: '' | Sex;
  ageBand: string;
  status: BatchStatus;
  /** Why the file cannot be sent (checked in the browser before anything is created). */
  problem: BatchProblem | null;
  /** Message of the last failure (server text when there is one). */
  error: string;
  caseId: string | null;
  caseLabel: string | null;
  uploaded: boolean;
  runId: string | null;
}

const lower = (name: string) => name.toLowerCase();

export const isNiftiGz = (name: string) => lower(name).endsWith('.nii.gz');
export const isPlainNifti = (name: string) => lower(name).endsWith('.nii');

/** The file name without `.nii.gz` / `.nii`, cut to the longest reference. */
export function referenceFromName(name: string): string {
  const base = isNiftiGz(name) ? name.slice(0, -7) : isPlainNifti(name) ? name.slice(0, -4) : name;
  return (base || name).slice(0, REFERENCE_MAX_LENGTH);
}

export const fileKey = (file: File) => `${file.name}\u0000${file.size}\u0000${file.lastModified}`;

/** Can uncompressed `.nii` files be gzipped in this browser before upload? */
export const canCompress = () => typeof CompressionStream !== 'undefined';

/** What the browser can tell before upload; everything else is checked by the server, as for one case. */
export function fileProblem(file: File): BatchProblem | null {
  if (!isNiftiGz(file.name) && !isPlainNifti(file.name)) return 'extension';
  if (file.size === 0) return 'empty';
  if (isPlainNifti(file.name) && !canCompress()) return 'noCompression';
  return null;
}

export function newRow(file: File, duplicate = false): BatchRow {
  const problem = duplicate ? 'duplicate' : fileProblem(file);
  return {
    key: fileKey(file),
    file,
    reference: referenceFromName(file.name),
    sex: '',
    ageBand: '',
    status: problem ? 'invalid' : 'ready',
    problem,
    error: '',
    caseId: null,
    caseLabel: null,
    uploaded: false,
    runId: null,
  };
}

/**
 * Add `files` to `rows`, up to `max` rows in total. A file already in the table (same name, size and
 * date) is skipped. Returns the new rows and how many files did not fit.
 */
export function addFiles(rows: readonly BatchRow[], files: readonly File[], max: number): { rows: BatchRow[]; dropped: number } {
  const next = [...rows];
  const seen = new Set(rows.map((row) => row.key));
  let dropped = 0;
  for (const file of files) {
    const key = fileKey(file);
    if (seen.has(key)) continue;
    if (next.length >= max) {
      dropped += 1;
      continue;
    }
    seen.add(key);
    next.push(newRow(file));
  }
  return { rows: next, dropped };
}

/**
 * The file to upload: a `.nii.gz` as is, a `.nii` gzipped in the browser (the server accepts only
 * gzip-compressed NIfTI, as for a single case).
 */
export async function asNiftiGz(file: File): Promise<File> {
  if (isNiftiGz(file.name)) return file;
  const stream = new Response(await file.arrayBuffer()).body;
  if (!stream) throw new Error('compression unavailable');
  const gz = await new Response(stream.pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
  return new File([gz], `${file.name}.gz`, { type: 'application/gzip' });
}

/** The newest pipeline version whose input set is exactly the batch's role. */
export function batchPipeline(pipelines: readonly PipelineSummary[]): PipelineSummary | null {
  const matching = pipelines.filter((p) => inputSetName(p, BATCH_ROLES) !== null);
  matching.sort((a, b) => b.version.localeCompare(a.version, undefined, { numeric: true }));
  return matching[0] ?? null;
}

/** Rows that the next submission sends: ready ones the first time, failed ones on a retry. */
export const pendingRows = (rows: readonly BatchRow[]) => rows.filter((row) => row.status === 'ready' || row.status === 'failed');

/** One CSV field; a text that a spreadsheet would read as a formula is prefixed with a quote. */
function csvField(value: string): string {
  const safe = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return /[",\r\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

/** Correspondence table, built in the browser only (it is never sent to the server). */
export function correspondenceCsv(header: readonly string[], rows: readonly (readonly string[])[]): string {
  return [header, ...rows].map((line) => line.map(csvField).join(',')).join('\r\n') + '\r\n';
}
