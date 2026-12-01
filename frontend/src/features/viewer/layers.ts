import type { Artifact } from '../../api/v1';

/** The three layers of the read-only viewer, in drawing order (background first). */
export type LayerKind = 'template' | 'lesion' | 'disconnection';

/** Artefact type (contracts/artefact-types.yaml) each layer is taken from. */
export const LAYER_ARTEFACT_TYPE: Record<LayerKind, string> = {
  template: 'ct_mni',
  lesion: 'lesion_mask_mni',
  disconnection: 'fdisconnection_map',
};

export const LAYER_ORDER: readonly LayerKind[] = ['template', 'lesion', 'disconnection'];

export interface LayerSpec {
  kind: LayerKind;
  artifact: Artifact;
}

/**
 * Where the background comes from: the run's own CT in MNI space, the MNI152 template that the
 * server serves from its `viewer-template` reference bundle, or nothing.
 */
export type BackgroundSource = 'ct' | 'mni' | 'none';

/**
 * Layers the viewer can show for a run: the first artefact of each supported type.
 * The background is the run's own `ct_mni` when the normalisation produced one; otherwise the
 * viewer asks the server for its MNI template (`GET /v1/viewer/template`), which is never part of
 * the application itself (see README.md in this folder).
 */
export function selectLayers(artifacts: Artifact[]): LayerSpec[] {
  const specs: LayerSpec[] = [];
  for (const kind of LAYER_ORDER) {
    const artifact = artifacts.find((a) => a.artefact_type === LAYER_ARTEFACT_TYPE[kind]);
    if (artifact) specs.push({ kind, artifact });
  }
  return specs;
}

/** The run needs the server's MNI template when it has overlays but no `ct_mni` background. */
export function needsServerTemplate(specs: LayerSpec[]): boolean {
  return specs.some((spec) => spec.kind !== 'template') && !specs.some((spec) => spec.kind === 'template');
}

/** NiiVue infers the format from the file name; name the in-memory bytes by their gzip magic number. */
export function niftiName(kind: LayerKind, data: ArrayBuffer): string {
  const bytes = new Uint8Array(data, 0, Math.min(2, data.byteLength));
  const gzipped = bytes.length === 2 && bytes[0] === 0x1f && bytes[1] === 0x8b;
  return `${kind}${gzipped ? '.nii.gz' : '.nii'}`;
}
