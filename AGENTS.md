# BattINFO agent guide

Read this before you change code in this repository. It says which API to build on, where each kind of truth lives, which files are generated, and which checks CI runs. The pull-request process and the deprecation policy are in [CONTRIBUTING.md](CONTRIBUTING.md).

## What the repository is

BattINFO is a Python package with a CLI (`battinfo`), plus the JSON Schemas and mapping tables behind it. It validates battery metadata written as plain JSON and emits JSON-LD typed with classes from the EMMO domain-battery and domain-electrochemistry ontologies. The ontologies are normative and are not edited here; `battinfo.ttl` pins the versions a release imports.

Package code is in `src/battinfo/`, schemas and mappings in `assets/`, example records in `examples/`, the Sphinx docs in `docs/` and the guide notebooks in `docs/guides/`. `web/` is the battinfo.org site (Next.js), which vendors the schemas, examples and records context.

## Set up and run the checks

The project uses [uv](https://docs.astral.sh/uv/) with a committed `uv.lock`. It needs Python 3.11 or newer, and CI tests 3.11–3.14 on Linux and Windows. A further CI job installs the lowest version that `pyproject.toml` allows of each core, `publish` and `processing` requirement, on Python 3.11, and runs part of the suite against them. Raise a floor only when battinfo needs the newer release, and run `uv lock` in the same change; `tests/test_packaging_metadata.py` fails while the lock disagrees.

```bash
uv sync --all-extras    # .venv from uv.lock, with the dev, docs and feature extras
uv run pytest -q tests
```

These are the commands CI runs (`.github/workflows/ci.yml` and `docs.yml`). Run the ones your change touches before you commit:

```bash
uv run ruff check src tests scripts .tools
uv run ruff format --check src tests scripts .tools
uv run mypy
uv run pytest -q tests --cov=battinfo
uv run python .tools/quality/lint_identifier_policy.py
uv run python scripts/sync_examples.py --check
uv run python scripts/assemble_context.py --check
uv run python scripts/gen_context.py --check
uv run python .tools/quality/run_doc_snippets.py
uv run pytest --nbmake docs/guides/ -q
uv run sphinx-build -b html -W --keep-going docs docs/_build/html
```

CI also lints every workflow file with [actionlint](https://github.com/rhysd/actionlint), which passes each `run:` script to shellcheck, so run `actionlint` before you push a change to `.github/workflows/`. `tests/test_release_workflow.py` checks the conditions in `release.yml` that keep PyPI uploads to pushed tags, and `tests/test_docs_deploy.py` runs `docs-deploy.sh` against a scratch gh-pages tree, the ontology it publishes for a final tag included. After `uv build`, the CI package job runs `scripts/check_distribution.py dist`, which fails when the wheel or the sdist carries other metadata than `pyproject.toml` declares, or the sdist holds the tests.

The test suite runs with sockets disabled (pytest-socket, set in `pyproject.toml`). Mock network calls; a test that really needs the network opts in with `@pytest.mark.enable_socket`. Coverage has to stay at or above the `fail_under` floor in `pyproject.toml`.

The doc-snippets job executes the code blocks of the pages listed in `SNIPPET_FILES` in `.tools/quality/run_doc_snippets.py`, and the `::` examples in the docstring of each module listed there (`src/battinfo/ws.py`). Add a new how-to page to that list, and put `<!-- doc-snippet: skip -->` on the line above any block that cannot run offline. The Sphinx build turns warnings into errors and needs pandoc on the PATH to render the notebooks.

`.tools/quality/run_verification.py` is a shorter acceptance gate: the three acceptance test files, `tests/installed_smoke.py` and a wheel build. Pass `--report-json <path>` for a machine-readable summary. Key paths are also listed in `.tools/agent/manifest.json`, and `tests/test_agent_readiness.py` checks that those paths exist.

## The record model

Every record is one of 22 entity kinds registered in `ENTITY_KINDS` in `src/battinfo/entities.py`. Each kind has a JSON Schema in `assets/schemas/`, a records folder, an IRI namespace and a JSON-LD emitter. Most come in pairs. A spec is the reusable description (a datasheet, a formulation, a protocol); an instance is one physical thing or one event, and it points at its spec.

| Family | Spec kind | Instance kind |
|---|---|---|
| Cell | `cell-spec` | `cell` |
| Test | `test-protocol` | `test` |
| Material | `material-spec` | `material` |
| Electrode | `electrode-spec` | `electrode` |
| Separator | `separator-spec` | `separator` |
| Current collector | `current-collector-spec` | `current-collector` |
| Electrolyte | `electrolyte-spec` | `electrolyte` |
| Housing | `housing-spec` | `housing` |
| Equipment | `equipment-spec` | `equipment`, `channel` |
| Parameter set | none | `parameter-set` |
| Dataset | none | `dataset` |
| Organization | none | `organization` |

A kind has four names and they do not always agree. The physical cell is entity type `cell`, record key `cell_instance`, folder `cell-instance` and IRI namespace `cell/`. The test protocol is entity type `test-protocol` with record key `test_spec`, and users and the CLI call it a test spec (`battinfo template test-spec`, with `test-protocol` kept as a hidden alias). All spec kinds mint IRIs under `https://w3id.org/battinfo/spec/`, and parameter sets share `https://w3id.org/battinfo/dataset/` with datasets (IDENTIFIER_POLICY 6.3), so never infer a record's type from its IRI; read the record. Instances use their own noun (`cell/`, `material/`, `channel/` and so on).

When code needs to dispatch on record type, derive it from the registry (`kind_for_doc`, `kind_for_type`, `save_entity_path`) rather than writing another hard-coded list.

Identifiers are deterministic. `stable_uid(seed)` turns an identity seed into the dashed 16-character uid, so saving the same cell, material lot or collection twice lands on the same IRI instead of a duplicate. The base in front of the uid comes from the record's container: a workspace or batch folder records `https://w3id.org/battinfo/id/1001/` when it is created, one that records none keeps the old form `https://w3id.org/battinfo/{segment}/{uid}`, and the paths without one take `base=` (`battinfo.namespace.base_prefix`). A seed takes another record's IRI in the old form (`entities.seed_iri`), so a uid never depends on the base. Before a submit or deposit, an `/id/1001/` IRI the registry holds in the old form is adopted wherever it is named (`battinfo._adoption`), and a save into a folder that holds the old form adopts it there. Seed builders live in `entities.py` or call into it: free-text identity fields go through `seed_text`, a cell spec's chemistry enters as its vocabulary key (from `CHEMISTRY_SEED_KEYS`, frozen with 0.8.0, not the vendored vocabulary), and a test is seeded as one run (`test_identity_seed`: cell, kind, protocol IRI or else name, and the first data file's locator, else a start time the caller gives, else a name the caller gives, never a generated title; see `given_test_name`). A seed change keeps an IRI already saved under the old rule: the save mints under both rules and reuses the saved record when it has the same identity (`entities.keep_legacy_uid`, `Workspace._hold_saved_iris`). Seed rules are a public contract from 0.8.0 on. `tests/test_golden_iris.py` holds the IRI every minting path gave each case when the 0.8.0 identity freeze began, and a change that moves one lists it there in `MOVED`, with the reason, and in the changelog. An IRI a record already has (pinned, imported, or given by an earlier save, in this session or an earlier one in the same folder) is never minted again: `_workspace._disambiguate_entity_ids` content-mints only the records minted in the current pass, and `Workspace._hold_saved_iris` keeps a colliding record on the IRI it is already saved under (it compares the whole saved document, a cell spec's `properties` included, and tries a record's plain old-rule IRI as well as the one the old pass re-minted it to), and a load or add that repeats a record of the session returns that record (`Workspace._session_view` decides what counts as the same record). The paths IDENTIFIER_POLICY 5.4 names mint outside this contract until 0.9 (the component and equipment builders without a uid, a batch-path cell without a serial number, the interop importers), and a seed change after 0.8.0 follows 5.5: it keeps old IRIs findable through a legacy-seed lookup. From 0.8.1 a parameter file's fingerprint leaves out the file's top-level `Metadata` and `@context` (`_bpx_layout.without_file_metadata`). `legacy_bpx_content_digest` keeps the 0.8.0 rule, and `save_record` keeps a saved 0.8.0 record of the same source bytes on its IRI (`api/_parameters._with_saved_parameter_file`). Minting rules, namespaces and reserved segments are governed by `IDENTIFIER_POLICY.md`; CI checks the cell-spec, cell and dataset example IRIs with `lint_identifier_policy.py`.

Every record body may also carry a `handle`, a display slug unique within one registry workspace (`flores-ocv/graphite-aq-1-063b77-cell`). It is not an identifier: renaming never moves an IRI, and code reads structured fields rather than parsing handles. `battinfo.naming` builds handles and titles from structured parts and holds the kind-word table; the rules are in `docs/howto/name-your-records.md`.

The JSON Schema is the save-time contract and the pydantic models in `src/battinfo/bundle.py` are the authoring surface. A schema property the models cannot reach is data a user cannot write, so `tests/test_schema_model_parity.py` checks that every one is reachable. A record read with `from_record` and written with `to_record` has to say what it said, so `tests/test_model_round_trip.py` sends every packaged example of the five modelled types through its model and fails on a difference its `ALLOWED` list does not explain. `SCHEMA_VERSION` in the same file is the `schema_version` stamped on every record.

## Which API to build on

`battinfo.workspace(root)` is the authoring API. It returns an `AuthoringWorkspace` from `src/battinfo/ws.py`, and its methods cover the path from raw files to a published record:

- `ws.convert()` turns raw cycler files into BDF tables (needs the `processing` extra).
- `ws.search(...)` finds existing records, and `ws.load(...)` brings one into the session by reference. Given a draft file written by `ws.template(...)`, `ws.load` authors a new cell spec, test spec or equipment spec instead.
- `ws.add(type, ...)` accepts `cell`, `test`, `equipment`, `material_spec`, `material`, `electrode_spec`, `electrode` and `parameter_set`. A test added with `data=` also gets dataset records for its files.
- `ws.save()` validates under the strict policy by default and writes each record to `<root>/.battinfo/records/<folder>/`.
- Set funding, ORCID and licence once with `ws.project(...)`, `ws.contributor(...)` and `ws.license(...)`; `ws.save()` stamps them onto every record.
- `ws.preview_jsonld()` writes the JSON-LD graph a Zenodo deposit would carry and prints the publication checks. `ws.zenodo()` makes the deposit and leaves a draft unless you pass `publish=True`.
- `ws.submit()` sends this session's records to the registry review queue: what the last `ws.save()` wrote, and the equipment records `ws.add("equipment")` saved when it was called. `ws.publish()` does save and submit in one call, with a Zenodo deposit first when `zenodo=True`.
- `ws.login(api_key=...)` stores the registry key in the workspace's own `.battinfo/credentials`. `ws.credentials_status()` and `ws.has_credential(name)` say which credentials a workspace has and where each comes from, without the values.
- `ws.import_(...)` rebuilds a workspace from a published `battinfo.json`, and `ws.export(fmt)` writes the saved cell specs, cells, test specs, tests and datasets as RDF.

`help(ws.add)` and `ws.commands()` list the rest. A minimal offline session:

```python
import battinfo

ws = battinfo.workspace("lab", registry_url=None)  # None: no registry lookups
spec = battinfo.CellSpec(
    manufacturer="Example Lab", model="R2032 graphite half cell",
    format="coin", chemistry="li-ion",
)
ws.add("cell", spec=spec, serial_numbers=["C01", "C02"])
ws.add("test", type="cycling", cell="C01")
ws.add("material_spec", name="Graphite SLP30", kind="graphite")
ws.save()            # lab/.battinfo/records/<folder>/*.json
ws.preview_jsonld()  # lab/battinfo.preview.jsonld, then the publication checks
```

Left out, `registry_url` is `BATTINFO_REGISTRY_URL` from the environment, then from the workspace's `.battinfo/credentials`, else the production registry, looked up each time it is used; pass `registry_url=None` whenever a session must stay offline.

Credentials belong to their workspace. Each one is looked up in one order (an argument passed to the call, a value `ws.login()` set in this session, an environment variable, the workspace's `.battinfo/credentials`, then the default) by `AuthoringWorkspace._credential()`, and nothing writes them to `os.environ`. New code that needs a credential goes through that method, and code that checks for one asks `ws.has_credential(name)`, not `os.environ`. A file that holds secrets is written with `battinfo._jsonio.write_private_text`, which writes it atomically and readable by its owner only.

A few record types are written outside the workspace. Separators, current collectors, electrolytes and housings go through `battinfo.api.create_component_spec` and `save_component_spec` (and the `*_component_instance` pair), as in `docs/howto/build-a-cell-from-components.md`. Organizations have `battinfo.api.create_organization` and `save_organization`. Datasets that describe files already archived elsewhere, collection members among them, use the `battinfo.Dataset` model with `battinfo.save_dataset`.

For one record without a workspace, use the record models. `battinfo.publish(...)` takes a `CellSpec` only; a `Cell`, `TestSpec`, `Test` or `Dataset` is saved with `save_cell_instance`, `save_test_spec`, `save_test` or `save_dataset`, which mint its IRI. Detailed cell composition (bill of materials, electrode coatings, electrolyte recipe) is built with the helpers in `battinfo.authoring`, such as `bom`, `electrode`, `electrolyte_recipe` and `separator_spec`.

Do not build on `battinfo.Workspace`. That name is the object-graph engine behind the workspace, now at `battinfo._workspace.Workspace`; the top-level alias warns and is due to be removed in 0.9.0. The curated top level is the `__all__` list in `src/battinfo/__init__.py`. Other names still import from `battinfo` with a `DeprecationWarning` (`_LAZY_EXPORTS`), so new code imports them from their home module, for example `from battinfo.authoring import bom`. Retired class names such as `CellSpecification` resolve through `_DEPRECATED_ALIASES`.

The workspace is for describing and publishing. Reading published data goes through `battinfo.registry.Registry` (`list`, `get`, `links`, `files`, `download`, `read`, `catalog`), which is provisional in 0.8; `docs/howto/read-registry-data.md` shows it in use. Importers and exporters for other formats (BPX, Battery Data Commons, battdat, BattInfoConverter JSON-LD, Discovery, the solid-state database, and the aurora-unicycler, bmgen, PyBaMM and UCP protocol formats) live in `battinfo.interop`.

The CLI also has a folder-based batch path (`battinfo push`, `battinfo batch ...`, `battinfo dataset ...`, code in `src/battinfo/contribution.py`). The README lists it as in development; new work should go through the workspace.

## Dataset collections

A collection is not a separate kind. It is a `dataset` record with `additional_type=["DatasetSeries"]` (a DCAT 3 dataset series), and each member sets `series_id` to the collection's IRI. Code tests for one with `is_dataset_series()` in `src/battinfo/_util.py`. The collection IRI is seeded from its `access_url` and `name`, so both are frozen once published, and the collection has to be saved before its members. The collection itself, and members that describe files archived elsewhere, are written with `battinfo.Dataset` and `battinfo.save_dataset`. Members made from local data files can come from `ws.add("test", data=..., series_id=...)`, which sets `series_id` on every dataset it creates. Membership is not identity, so `series_id` stays out of every IRI seed. The worked example is `docs/howto/publish-a-dataset-collection.md`.

## Where IRIs come from

`assets/mappings/domain-battery/property_map.curated.json` maps property keys to EMMO classes and is the source of truth for property IRIs. Units are in `unit_map.curated.json`, controlled values (format, chemistry, cell configuration, electrode basis) in `entity_type_map.json` and materials in `material_map.json`. The `*.candidates.json` files beside them are generated review input. Do not write ontology IRIs as bare strings in business logic.

BattINFO never mints IRIs for scientific concepts (IDENTIFIER_POLICY.md section 14). A quantity or battery class missing from EMMO is added upstream. Until then a property key with no mapped class keeps its value in the RDF, but its quantity node carries only its value-basis class (for example `ConventionalProperty`) and the key as `skos:prefLabel`, and validation warns `semantic.property_unmapped`. Code never generates a `battinfo:` class name; `scripts/gen_battinfo_vocab.py` fails if it finds one. The upstream queue is `docs/internal/ontology-additions-needed.md`.

Chemistry labels are a two-level vocabulary of 33 electrochemical couples in the `chemistry` section of `entity_type_map.json`. An entry may name a `broader` label (`li-mno2` under `li-metal`). Older spellings marked `alias_of` (`li-primary`, `alkaline`, `znmno2`) still resolve, and validation flags them with `semantic.controlled_value_superseded`. Synonyms marked `synonym_of` (`lithium-ion`, `nimh`, `lifepo4`, `ncm811`) are other spellings that mean exactly their label. Each carries a copy of its label's payload, validates with no spelling warning and is never listed or read back as a label. A chemistry synonym gets `semantic.seeds_as_written`, because `CHEMISTRY_SEED_KEYS` holds no synonym and is not extended for one. The generated table is in `docs/pages/property-reference.md`. Half cells type as `BatteryHalfCell` and `HalfCellDevice`, never as `ElectrochemicalHalfCell`. The declared chemistry decides the battery classes: an electrode basis adds its class only when the label its entry names in `battery_types_chemistry` is the cell's chemistry or one broader or narrower than it, so a zinc cell with an MnO2 positive is never a lithium battery. Under a chemistry outside the vocabulary, only a positive whose couple fixes the negative electrode adds its class, when the full cell states that negative (MnO2 with lithium). A chemistry entry may name the `negative_electrode_basis` its couple always has, and validation refuses a record that contradicts it (`semantic.chemistry_electrode_conflict`, an error under strict and publisher). When the chemistry or the negative electrode basis is a key 0.8.3 did not ship (outside `VOCABULARY_KEYS_0_8_3` in `validate/semantic.py`, such as a synonym), the conflict is a warning under every policy, because 0.8.3 saved such a record and loading validates under strict; `tests/test_vocabulary_compatibility.py` holds those spellings to the errors 0.8.3 gave.

Material kinds are in `src/battinfo/data/vocab/material_kinds.json`, of which the registry keeps a copy that reads `aliases` only. A kind's `aliases` resolve an explicit kind and the name or product of a spec that has none, and that kind enters the spec's IRI. Its `synonyms` (`ncm523` for `nmc532`) resolve an explicit kind only, so code that reads a name goes through `resolve_material_kind_from_name`, never `resolve_material_kind`, and so does the seed of a parameter set saved without an id (`_seeded_parameter_set_uid`), which reads its stored target as written. An older spelling (`older_spellings`, such as `ncm532`) stays in `aliases` so it keeps resolving, and authoring and validation warn on it (`semantic.material_kind_older_spelling`).

Emitters and the validator use `src/battinfo/data/context/records.context.v1.json`, the bundled copy of `https://w3id.org/battinfo/context/records/v1.json`, generated by `scripts/gen_context.py`. A published context version must keep its meaning: add terms, do not rename or remove them, and put a breaking change in a new v2 file. When an emitter starts stacking a new class, its term has to reach this file (`EMITTER_CLASS_TERMS` in the script), or `tests/test_jsonld_type_guards.py` fails. `record_to_jsonld` refuses any document, of every record type, whose bare `@type` its own `@context` does not define as a class (`type_term_issues()` in `validate/jsonld.py`, the same check the validator runs), so there is no allow list to extend. A class named in the test-method vocabulary (`src/battinfo/data/vocab/test-method/`) or in an emitter's lookup table (the tables `label_to_compact()` reads) reaches it without an entry there; `tests/test_mapping_governance.py` checks that the test-method and current-collector classes resolve in v1 and in the bundled EMMO context.

`records.context.json` in the same folder is a different file. `scripts/assemble_context.py` builds it from the `slot_uri` declarations in the LinkML modules under `schema/`, and `tests/test_context_property_iris.py` fails if its property terms disagree with the curated property map.

The v1 context and the schemas are frozen from the v0.8.0 tag (IDENTIFIER_POLICY.md section 11.1), and both rules are enforced. `tests/fixtures/context/records-v1-0.8.0.json` holds every v1 term as 0.8.0 ships it: `tests/test_context_v1_freeze.py` fails when v1 changes or drops one of them or adds a JSON-LD keyword such as `@vocab`, and `gen_context.py` refuses to write such a v1. `PRE_RELEASE_CORRECTIONS` in that script is closed, and the build no longer applies it. RELEASING.md says when the snapshot is taken. A schema under `src/battinfo/data/schemas/`, which the registry serves at its `$id`, changes in place only in `description`, `title`, `$comment` or `examples`; any other change, a new optional property included, needs a new versioned URL, so do not edit what a released schema in `assets/schemas/` accepts. A changed schema goes to `assets/schemas/v2/<name>.schema.json` (and its packaged copy), with its `$id` under `schema/v2/` and its `$ref`s to the shared modules climbing out with `../modules/`; the entity kind's `schema_file` names it, as parameter sets name `v2/parameter-set.schema.json` and datasets `v2/dataset.schema.json`. A schema under `v2/` is frozen like any other from the first release tag that contains it, and where its next version goes is part of the 0.9 layout. Against each release tag from v0.8.0 on that the commit contains, `tests/test_context_v1_freeze.py` also checks v1 against the tag's v1 and snapshot, and `tests/test_schema_freeze.py` checks each tagged schema. The CI test job fetches the tags for this; a shallow clone skips both.

## Naming keys and labels

- Keys are snake_case.
- Processes take the -ing form: `discharging_capacity`, `charging_c_rate`, `minimum_discharging_temperature`. Older spellings such as `discharge_c_rate` are still read, but new keys do not use them.
- Electrodes are positive and negative (`positive_electrode_basis`, `negative_electrode_basis`), never anode and cathode. `anode_sheet_count` and `cathode_sheet_count` in the construction schema are older exceptions; do not add more.
- A key should say what it holds without a glossary. `value_basis` (nominal, measured, rated or conventional) replaced `co_type`, which is still accepted on read.
- A rename keeps the old name working. Python names warn with a `DeprecationWarning` for one release (see CONTRIBUTING.md), old record keys and labels keep resolving, and either way the change gets a `CHANGELOG.md` entry.

## Sources of truth and generated files

Edit the source, then regenerate. A CI step or a test fails when a generated copy drifts.

| Edit | Generated or copied into | How |
|---|---|---|
| `assets/schemas/` | `src/battinfo/data/schemas/` | copy the file; `tests/test_schema_assets_sync.py` compares the trees |
| `battinfo.namespace` | the record IRI `pattern`s in `assets/schemas/`, `src/battinfo/data/schemas/` and the cell-spec profile | `uv run python scripts/sync_schema_iri_patterns.py`; `tests/test_schema_iri_patterns.py` fails on drift |
| `assets/mappings/domain-battery/` | `src/battinfo/data/mappings/domain-battery/` | copy the file; `tests/test_mapping_governance.py` compares them |
| `examples/` | `src/battinfo/data/examples/` | `uv run python scripts/sync_examples.py` |
| `schema/*.yaml` (LinkML) | `src/battinfo/data/context/records.context.json` | `uv run python scripts/assemble_context.py` |
| emitter terms | `src/battinfo/data/context/records.context.v1.json` | `uv run python scripts/gen_context.py` |
| `records.context.v1.json`, before the v0.8.0 tag | `tests/fixtures/context/records-v1-0.8.0.json` | `uv run python scripts/gen_context.py --write-snapshot`, which also writes v1 and refuses once the tag exists; `tests/test_context_v1_freeze.py` checks v1 against it |
| `docs/records/_fragments/`, schemas, emitters | `docs/records/*.md` | `uv run python scripts/gen_reference_records.py` |
| CLI commands | `docs/pages/cli-reference.md` | `uv run python scripts/gen_cli_reference.py` |
| mapping tables | `docs/pages/property-reference.md` | `uv run python scripts/gen_property_reference.py` |
| interop importers | `docs/pages/interop-recovery.md` | `uv run python scripts/gen_interop_recovery.py` |
| records context, LinkML schema | `assets/vocab/battinfo-records.ttl` | `uv run python scripts/gen_battinfo_vocab.py` |
| mapping tables, emitter terms | `assets/vocab/emmo-labels.ttl` | `uv run python scripts/gen_emmo_labels.py` |
| examples, emitters | `web/lib/showcase.generated.ts`, `web/lib/jsonld.generated.ts` | `scripts/gen_web_examples.py`, `scripts/gen_web_jsonld.py` |
| `ENTITY_KINDS` (a kind's `schema_file`), the schemas' `$ref`s | `src/battinfo/data/schema-index.json` | `uv run python scripts/gen_schema_index.py`; `tests/test_schema_index.py` runs its `--check` |
| schemas, examples, records context | the other `web/lib/*.generated.ts` files | `npm run sync:schemas`, `sync:examples`, `sync:context` in `web/` |
| `CITATION.cff` (title, abstract, authors, keywords, licence) | `.zenodo.json`, which Zenodo reads instead, with the grants added | by hand; `tests/test_packaging_metadata.py` fails when they disagree |
| the version (`__version__` in `src/battinfo/__init__.py`) | `battinfo.ttl`, `CITATION.cff`, `SECURITY.md`, the `Changelog` URL in `pyproject.toml`, `docs/records/*.md`, `web/lib/showcase.generated.ts`, `src/battinfo/data/schema-index.json` | `uv run python scripts/set_version.py X.Y.Z`; `tests/test_set_version.py` runs its `--check` |
| EMMO pins in `battinfo.ttl` | `src/battinfo/data/context/domain-battery.context.json`, `tests/fixtures/emmo/closure-terms.json` | set `PINNED_VERSION` in `.tools/quality/refresh_emmo_context.py`, run it, then run `.tools/quality/emmo_closure_terms.py` (both read the release tags online) |

The record-type pages under `docs/records/` run each authoring snippet against the current library and validate the result under the strict policy. A change to a schema, the API or an emitter that alters a reference record must regenerate that chapter in the same commit.

## Where to write

Transient output goes under `.battinfo/` (gitignored) or a test's temporary directory. Do not edit `src/battinfo/data/` by hand except to copy in a changed schema or mapping table, or to change a file in `src/battinfo/data/samples/`, the tutorials' sample data, which has no other copy. Edit `examples/` only when the task is about the examples themselves. Keep work logs and planning notes out of commits; `WORK_LOG.md` and `CLAUDE.md` are already in `.gitignore`.

Package code deletes folders through `battinfo._fs_guard`: `remove_tree` for a folder a caller named or read from a manifest, passing the operation's inputs, and `remove_temp_tree` for a temporary folder the code made itself. Code that deletes files in a folder but not the folder checks it with `require_apart` against what it reads. An output root BattINFO creates gets the marker from `write_marker`; a new kind of entry at the top of such a root, or a new file name in one of its record or report folders, also needs a place in the layouts in `_fs_guard.py`, which recognise roots made before the marker. `tests/test_fs_guard.py` fails if any other module calls `shutil.rmtree`, or if a root this version builds is not recognised without its marker. A path field in a workspace manifest model goes through `check_relative_path` from the same module, and a file named after a record goes through `entities.save_entity_path`, which takes only a dashed uid (`is_dashed_uid`).

## Key source files

| Path | What it holds |
|---|---|
| `src/battinfo/entities.py` | the entity-kind registry, the uid minting primitive and the uid grammar |
| `src/battinfo/ws.py` | `battinfo.workspace()` and `AuthoringWorkspace` |
| `src/battinfo/bundle.py` | the record models and `SCHEMA_VERSION` |
| `src/battinfo/api/` | create, save, query, template and resolver-publish functions |
| `src/battinfo/jsonld.py`, `src/battinfo/transform/` | the JSON-LD emitters (`record_to_jsonld`) |
| `src/battinfo/validate/` | schema, semantic, reference, SHACL and publication validation; policies `default`, `strict`, `publisher` and `ingest` |
| `src/battinfo/registry.py` | the registry reader |
| `src/battinfo/interop/` | importers and exporters for external formats |
| `src/battinfo/cli.py` | the `battinfo` CLI |
| `src/battinfo/contribution.py` | the CLI batch path behind `battinfo push` |
