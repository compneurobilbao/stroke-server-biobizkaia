# Run provenance as W3C PROV

Every run of the v1 API has a provenance record (`RunProvenance`, normative definition in
[contracts/provenance.md](contracts/provenance.md)): pipeline id, version and SHA-256, platform
version, run inputs with their SHA-256 and declared origin, the slot choices (step implementation,
image digest, bundles with content digests, external tool `upstream` block), and one entry per
finished step attempt with its execution record and the step's own `provenance.json` (parameters,
inputs, outputs, bundles, software). `GET /api/v1/runs/{id}/provenance` returns it as stored.

`GET /api/v1/runs/{id}/provenance/prov` returns the same record expressed with the
[W3C PROV-O](https://www.w3.org/TR/prov-o/) vocabulary in JSON-LD (`application/ld+json`,
downloaded as `run-<id>.prov.jsonld`), so generic provenance and RDF tools can read it. The stored
record stays the source of truth: the export is computed from it on every request
(`backend/app/services/prov_export.py`) and adds nothing that is not in it, except the title, SPDX
licence and citation of the registered reference bundles (`reference_bundles` table, copied from
each `bundle.yaml`). The accounting block (submitting user, billing account) is left out.

Access is that of the record: whoever can read the run (the `run.read` check of the record: the case owner, users granted access
to the case, administrators) can download the export; anyone else gets 404
`run_not_found`, and a run without a record yet gets 404 `provenance_not_available`.

The export is not added to the run's artefacts: artefacts are files written by steps and sealed
in the case store, and the export is derived on demand, so it always matches the current record.

## Mapping

| Run record | PROV-O | Identifier (`@id`) |
|---|---|---|
| the run | `prov:Activity`, `ss:PipelineRun`; `prov:startedAtTime` (first step start), `prov:endedAtTime` (`finished_at`), `ss:createdAt`, `ss:status`, `ss:seed`, `ss:inputSet`, `ss:runPlan` | `urn:uuid:<run_id>` |
| platform | `prov:SoftwareAgent` the run `prov:wasAssociatedWith`, through a `prov:qualifiedAssociation` whose `prov:hadPlan` is the pipeline | `urn:stroke-server:platform:<version>` |
| pipeline definition (`pipeline.sha256`) | `prov:Entity`, `prov:Plan`; used by the run | `urn:sha256:<hex>` |
| run inputs (`inputs[]`) | `prov:Entity`, `ss:File`; used by the run; `ss:declaredOrigin` copies `inputs[].origin` | `urn:sha256:<hex>` |
| step attempt (`steps[]`) | `prov:Activity`, `ss:StepRun`; `prov:startedAtTime` / `prov:endedAtTime` from the execution record (else from the step's `provenance.json`), `ss:slot`, `ss:attempt`, `ss:outcome`, `ss:executor`, `ss:runtime`, `ss:exitCode`, `ss:parameters`, `ss:software`; `dcterms:isPartOf` the run | `urn:stroke-server:run:<run_id>:slot:<slot>:attempt:<n>` |
| step implementation (`slots[].implementation`) | `prov:SoftwareAgent` the step attempt `prov:wasAssociatedWith`; `schema:name`, `schema:softwareVersion`, `ss:implementation`, `ss:stub`, `ss:image`, `ss:upstream` | `urn:stroke-server:step:<name>:<version>` |
| container image (`implementation.image`, `execution.image`) | `prov:Entity`, `ss:ContainerImage`; used by the step attempt; `schema:identifier` is the full image reference | `urn:sha256:<image digest>` |
| Apptainer image (`execution.sif_sha256`) | `prov:Entity`, `ss:ApptainerImage`; used by the step attempt | `urn:sha256:<hex>` |
| step inputs and outputs (`provenance.inputs[]`, `outputs[]`) | `prov:Entity`, `ss:File` with `schema:contentSize`, `ss:artefactType`, `ss:port`; inputs `prov:used`, outputs `prov:wasGeneratedBy` the attempt | `urn:sha256:<hex>` |
| reference bundles (`bundles[]`) | `prov:Entity`, `ss:ReferenceBundle` with `schema:name`, `schema:version`, `schema:license` (SPDX), `schema:citation`, `dcterms:title`; used by the step attempt | `urn:sha256:<content digest hex>` |

Files, images and bundles are identified by their content digest, so the output of one step and
the input of the next are the same node: lineage needs no extra links. A step attempt that used a
file another attempt generated also gets `prov:wasInformedBy` that attempt. Two files with the same
bytes are one entity (its `ss:port` and `ss:artefactType` list every role it had). Every
`schema:identifier` keeps the digest in the record's own form (`sha256:<hex>`, or the image
reference).

The `@context` declares `prov` (`http://www.w3.org/ns/prov#`), `xsd`, `schema`
(`https://schema.org/`), `dcterms` (`http://purl.org/dc/terms/`) and `ss`
(`urn:stroke-server:terms:`, terms of this platform, not resolvable). Timestamps are typed
`xsd:dateTime`; parameters, declared origins, the run plan, the `upstream` block and the software
list are JSON literals (`@json`, JSON-LD 1.1).

Example, abridged (one step):

```json
{
  "@context": {"prov": "http://www.w3.org/ns/prov#", "schema": "https://schema.org/", "ss": "urn:stroke-server:terms:", "...": "..."},
  "@graph": [
    {"@id": "urn:uuid:6f1c2a9e-...", "@type": ["prov:Activity", "ss:PipelineRun"],
     "prov:used": ["urn:sha256:c8feb380...", "urn:sha256:7039a115..."]},
    {"@id": "urn:stroke-server:run:6f1c2a9e-...:slot:lesion-intake:attempt:1",
     "@type": ["prov:Activity", "ss:StepRun"],
     "prov:startedAtTime": "2026-11-13T11:00:02.110Z", "prov:endedAtTime": "2026-11-13T11:00:31.871Z",
     "prov:wasAssociatedWith": "urn:stroke-server:step:lesion-qc:1.0.0",
     "prov:used": ["urn:sha256:cdaa7431...", "urn:sha256:7039a115..."],
     "dcterms:isPartOf": "urn:uuid:6f1c2a9e-..."},
    {"@id": "urn:sha256:8d1a6fe6...", "@type": ["prov:Entity", "ss:File"],
     "ss:port": "lesion_mask_mni", "prov:wasGeneratedBy": "urn:stroke-server:run:6f1c2a9e-...:slot:lesion-intake:attempt:1"}
  ]
}
```

## Tests

`tests/test_prov_export.py` maps the contract's worked example records
(`contracts/examples/provenance-run.json`, `provenance-run-plan.json`) and checks the PROV types,
one activity per step attempt with its times, agent and image, inputs and outputs, lineage, that
every digest of the record (inputs, outputs, bundles, images, pipeline) is an entity identifier,
bundle licence and citation, declared origins and that accounting is left out; it expands the
document with `pyld` when that package is installed (it is not a dependency). Through the API it
checks the media type and file name, that the export of a finished synthetic run carries every
digest of the stored record, the access rules (401 without a token, 404 for another researcher,
200 for an administrator) and that bundle licences come from the registry.
