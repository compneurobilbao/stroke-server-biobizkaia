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
  /** The server refused the file itself (413, 415, 422): a retry cannot help, so it is not retried. */
  refused: boolean;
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

export function newRow(file: File, duplicate = false, index = 0): BatchRow {
  const problem = duplicate ? 'duplicate' : fileProblem(file);
  return {
    key: `${fileKey(file)}\u0000${index}`,
    file,
    reference: referenceFromName(file.name),
    sex: '',
    ageBand: '',
    status: problem ? 'invalid' : 'ready',
    problem,
    error: '',
    refused: false,
    caseId: null,
    caseLabel: null,
    uploaded: false,
    runId: null,
  };
}

/**
 * Add `files` to `rows`, up to `max` rows in total. A file already in the table (same name, size and
 * date) gets its own row marked as a duplicate, which is never sent. Returns the new rows and how many
 * files did not fit.
 */
export function addFiles(rows: readonly BatchRow[], files: readonly File[], max: number): { rows: BatchRow[]; dropped: number } {
  const next = [...rows];
  const seen = new Set(rows.filter((row) => row.problem !== 'duplicate').map((row) => fileKey(row.file)));
  let counter = rows.length;
  let dropped = 0;
  for (const file of files) {
    if (next.length >= max) {
      dropped += 1;
      continue;
    }
    const key = fileKey(file);
    next.push(newRow(file, seen.has(key), counter));
    counter += 1;
    seen.add(key);
  }
  return { rows: next, dropped };
}

/**
 * The file to upload, under a neutral name so that the original file name never reaches the server
 * (it would travel in the multipart header otherwise): a `.nii.gz` as is, a `.nii` gzipped in the
 * browser as a stream (the server accepts only gzip-compressed NIfTI, as for a single case).
 */
export const UPLOAD_NAME = 'lesion_mask.nii.gz';

export async function uploadFile(file: File): Promise<File> {
  if (isNiftiGz(file.name)) return new File([file], UPLOAD_NAME, { type: 'application/gzip' });
  const source = typeof file.stream === 'function' ? file.stream() : new Response(await file.arrayBuffer()).body;
  if (!source) throw new Error('compression unavailable');
  const gz = await new Response(source.pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
  return new File([gz], UPLOAD_NAME, { type: 'application/gzip' });
}

/** The newest pipeline version whose input set is exactly the batch's role. */
export function batchPipeline(pipelines: readonly PipelineSummary[]): PipelineSummary | null {
  const matching = pipelines.filter((p) => inputSetName(p, BATCH_ROLES) !== null);
  matching.sort((a, b) => b.version.localeCompare(a.version, undefined, { numeric: true }));
  return matching[0] ?? null;
}

/** Rows that the next submission sends: ready ones the first time, failed ones (not refused files) on a retry. */
export const pendingRows = (rows: readonly BatchRow[]) =>
  rows.filter((row) => row.status === 'ready' || (row.status === 'failed' && !row.refused));

/** One CSV field; a text that a spreadsheet would read as a formula is prefixed with a quote. */
function csvField(value: string): string {
  const safe = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return /[",\r\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

const BOM = String.fromCharCode(0xfeff);

/**
 * Correspondence table, built in the browser only (it is never sent to the server). Starts with a
 * UTF-8 byte order mark so that spreadsheet programs show accented characters correctly.
 */
export function correspondenceCsv(header: readonly string[], rows: readonly (readonly string[])[]): string {
  return BOM + [header, ...rows].map((line) => line.map(csvField).join(',')).join('\r\n') + '\r\n';
}
