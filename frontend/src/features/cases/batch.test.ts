import { describe, expect, it } from 'vitest';
import { PIPELINE } from '../../test/casesMock';
import {
  addFiles,
  batchPipeline,
  correspondenceCsv,
  fileProblem,
  newRow,
  pendingRows,
  referenceFromName,
  uploadFile,
  UPLOAD_NAME,
} from './batch';

const file = (name: string, content = 'x', lastModified = 1) => new File([content], name, { lastModified });

describe('batch upload helpers', () => {
  it('derives the local reference from the file name', () => {
    expect(referenceFromName('lesion-01.nii.gz')).toBe('lesion-01');
    expect(referenceFromName('LESION.NII.GZ')).toBe('LESION');
    expect(referenceFromName('mask.nii')).toBe('mask');
    expect(referenceFromName('.nii.gz')).toBe('.nii.gz');
    expect(referenceFromName(`${'a'.repeat(80)}.nii.gz`)).toHaveLength(64);
  });

  it('checks what the browser can tell before upload', () => {
    expect(fileProblem(file('a.nii.gz'))).toBeNull();
    expect(fileProblem(file('a.nii'))).toBeNull();
    expect(fileProblem(file('a.txt'))).toBe('extension');
    expect(fileProblem(file('a.nii.gz.zip'))).toBe('extension');
    expect(fileProblem(file('a.nii.gz', ''))).toBe('empty');
    expect(newRow(file('a.txt')).status).toBe('invalid');
    expect(newRow(file('a.nii.gz')).status).toBe('ready');
  });

  it('adds files up to the batch limit and marks the same file twice as a duplicate', () => {
    const first = addFiles([], [file('a.nii.gz'), file('b.nii.gz'), file('a.nii.gz')], 5);
    expect(first.rows.map((row) => [row.file.name, row.status, row.problem])).toEqual([
      ['a.nii.gz', 'ready', null],
      ['b.nii.gz', 'ready', null],
      ['a.nii.gz', 'invalid', 'duplicate'],
    ]);
    expect(new Set(first.rows.map((row) => row.key)).size).toBe(3);
    expect(first.dropped).toBe(0);
    // Same name from another folder (other date): a different file.
    const second = addFiles(first.rows, [file('a.nii.gz', 'x', 2), file('c.nii.gz')], 4);
    expect(second.rows.map((row) => row.problem)).toEqual([null, null, 'duplicate', null]);
    expect(second.dropped).toBe(1);
  });

  it('sends ready rows first and failed rows on a retry, except files the server refused', () => {
    const rows = [
      newRow(file('a.nii.gz')),
      newRow(file('b.txt')),
      { ...newRow(file('c.nii.gz')), status: 'failed' as const },
      { ...newRow(file('d.nii.gz')), status: 'failed' as const, refused: true },
    ];
    expect(pendingRows(rows).map((row) => row.file.name)).toEqual(['a.nii.gz', 'c.nii.gz']);
  });

  it('uploads under a neutral name and gzips an uncompressed .nii in the browser', async () => {
    const gz = await uploadFile(file('patient-name.nii.gz', 'gz-bytes'));
    expect(gz.name).toBe(UPLOAD_NAME);
    expect(await gz.text()).toBe('gz-bytes');
    const out = await uploadFile(file('patient-name.nii', 'synthetic-header'));
    expect(out.name).toBe(UPLOAD_NAME);
    const bytes = new Uint8Array(await out.arrayBuffer());
    expect([bytes[0], bytes[1]]).toEqual([0x1f, 0x8b]);
  });

  it('picks the newest pipeline that accepts a single lesion mask in MNI space', () => {
    const older = { ...PIPELINE, version: '0.9.0' };
    const newer = { ...PIPELINE, version: '0.10.0' };
    const ctOnly = { ...PIPELINE, version: '9.0.0', input_sets: [{ name: 'ct', inputs: ['ct', 'lesion_native'] }] };
    expect(batchPipeline([older, ctOnly, newer])?.version).toBe('0.10.0');
    expect(batchPipeline([ctOnly])).toBeNull();
  });

  it('writes a CSV that a spreadsheet does not read as formulas', () => {
    const csv = correspondenceCsv(['Reference', 'Case'], [['=cmd()', 'sub-1'], ['a,"b"', '-2']]);
    expect(csv.charCodeAt(0)).toBe(0xfeff);
    expect(csv.slice(1)).toBe('Reference,Case\r\n\'=cmd(),sub-1\r\n"a,""b""",\'-2\r\n');
  });
});
