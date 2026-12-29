# Changelog

All notable changes to BattINFO are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

---

## [Unreleased]

### Added

- `src/battinfo/data/schema-index.json` lists, for each record kind keyed by the record's top-level key, the path and `$id` of the JSON Schema this release validates it against and every schema file that schema refers to, directly or through another file. The file also names the battinfo version it belongs to. It is generated from `battinfo.entities.ENTITY_KINDS` by `scripts/gen_schema_index.py`, `scripts/set_version.py` regenerates it, and `tests/test_schema_index.py` holds it and the validator's `PROFILE_TO_SCHEMA` to the kinds. A tool that pins BattINFO at a tag can read it there to find, for example, that datasets use `v2/dataset.schema.json`.
- A material spec's `kind`, an electrode spec's `active_material_kind`, a parameter set's `material_kind` and the `material_kind` of a parameter file part accept `ncm523`, `NCM 523` and `LiNi0.5Co0.2Mn0.3O2`, which name NMC532 in NCM order (nickel, cobalt, manganese). They resolve to `nmc532`, so a record built with `create_material_spec`, `create_electrode_spec`, `create_parameter_set` or `ws.add` stores `nmc532` and gets the IRI `nmc532` gives it, where earlier releases refused the spelling. `ws.add("parameter_set", material=...)` reads them too, after a material spec of the session with that name. They are `synonyms` of the kind in `material_kinds.json`: a spec without a kind never takes one from its name or product through a synonym, so a spec named `NCM523` without a kind keeps the IRI it had and still has no kind. `battinfo.materials.resolve_material_kind_from_name` resolves a name that way. A parameter set saved as written with the target `ncm523`, which earlier releases also saved, keeps its IRI, seeded from the target as written, and validation now warns `semantic.seeds_as_written` on it.
- The `material_kind` filters of `query_parameter_sets` and `collate_claims` resolve the stored kind as well as the one asked for, through every key, label, alias and synonym, case ignored, so a parameter set stored as `ncm523`, `NMC 532` or `Graphite` is found by its kind key, and one stored as `ncm523` also by `ncm523`. In the JSON-LD, a parameter set targeting `ncm523` is about `LithiumNickelManganeseCobaltOxide532`, where it was an untyped substance named `ncm523`, and an electrode spec whose stored `active_material_kind` is a spelling the electrode-basis map does not list, any label, alias or synonym of a kind such as `NCM 523`, `nmc 532` or `Si/Gr`, gets the electrode class of its kind beside its polarity class, where it had the polarity class only.
- Each publisher prefix lists its maintainers in `def/{prefix}/README.md`, which `scripts/check_def_vocabularies.py` requires. The `Prefix maintainers` workflow (`scripts/check_prefix_maintainers.py`) fails a pull request that changes a prefix's folder or register entry unless a maintainer listed on `main` opened it or approved its newest commit. `IDENTIFIER_POLICY.md` 6.4 (v1.8) and `def/README.md` state the rule.
- Prefix 1003 is in the register of publisher prefixes, held by BPX for definitions only. `def/1003/0.1.0/vocab.ttl` defines no terms yet, so `https://w3id.org/battinfo/def/1003` answers.
- Prefix 1004 is in the register, held by SINTEF for the definitions of the Battery Twin Envelope format. `def/1004/0.1.0/vocab.ttl` defines no terms yet.

### Changed

- The record schemas, `CONTRIBUTING.md`, `docs/guarantees.md`, `docs/scope.md`, section 11.1 of `IDENTIFIER_POLICY.md` (v1.7) and the comment on `SCHEMA_VERSION` now describe `schema_version` as the generation of key names a record was first written in (`0.1.0`, `1.0.0`, `0.2.0`). It is kept when a record is saved again, is not raised for additive changes and does not identify a revision of the schemas, and the value stays `0.2.0`. The schemas a record was checked against are named by the release that checked it, in its `schema-index.json` from the first release after 0.8.4 and in `ENTITY_KINDS` before that. In the schemas only the `schema_version` descriptions change, which the 0.8.0 freeze allows in place; the five schemas that had none (`channel`, `equipment-spec`, `equipment` and both parameter-set schemas) gain it.
- `ncm532` is an older spelling of `nmc532` (`older_spellings` in `material_kinds.json`), because in NCM order it names LiNi0.5Co0.3Mn0.2O2, not NMC532. It still resolves to `nmc532` wherever it did, so the records and IRIs earlier releases made with it stay as they are. Authoring warns with a `UserWarning` when it decides a kind, written as the kind or as the name or product of a spec without one, and validation warns `semantic.material_kind_older_spelling` on a material spec, electrode spec or parameter set (target or part) that stores it. Setting the kind to `nmc532` silences the warning and keeps the IRI.
- Registry submissions refuse a misspelled controlled value. A cell spec whose `format`, `chemistry`, `positive_electrode_basis` or `negative_electrode_basis` is a spelling slip of exactly one label, by the rule the `semantic.controlled_value_unmapped` warning uses to offer a label (`Li-ino` for `li-ion`, `graphit` for `graphite`, `NCM-811` for `nmc811`), gets `semantic.controlled_value_near_miss`, an error under the publisher policy. `ws.submit()` refuses such a record before anything is sent. `ws.publish(zenodo=True)` refuses a cell spec of the session that holds one before anything is saved, and one an earlier save left in the records folder, named by its file, before anything is uploaded or deposited, so no DOI is minted for it. `battinfo.publish()` to a registry destination and the curated cell-spec submission (`build_curated_cell_spec_submission`, `publish_curated_cell_spec` and the two `battinfo editorial` commands that call them) refuse it whatever `validation_policy` says, before anything is written or sent. `ws.zenodo()` deposits it with a warning, for a draft and a publish alike. The message names the label to write and, for a value meant as written, the new-term form in the issue chooser. A value that pairs materials with `|` or `+`, such as `NMC622 | Graphite`, is never a near miss, nor is one the JSON-LD export already reads as a label, such as `hard carbon`. The default, strict and ingest policies report nothing new, so `ws.save()` keeps such a chemistry or electrode basis with the warning as before. A caller that passes the publisher policy itself to a save, load or validate call gets the error where 0.8.x accepted the value. A `format` outside the schema's list was already a schema error under every policy. The `semantic.controlled_value_unmapped` warning of a near miss adds that `ws.submit()` and the publisher policy refuse the value; its code, severity and path are unchanged. `battinfo.publish(spec, validation_policy="publisher")` prints the error in the check before the IRI is minted.

## [0.8.4] - 2026-12-25

0.8.4 reads synonyms in the controlled vocabularies. A chemistry or electrode basis written as a synonym of a label, such as `lithium-ion` for `li-ion` or `LiFePO4` for `lfp`, validates with no warning about its spelling and types the JSON-LD like the label, and `battinfo values` lists the labels of each vocabulary that validation checks, with their synonyms. A cell spec whose chemistry is a synonym keeps the IRI 0.8.3 gave it, and validation warns `semantic.seeds_as_written`. `semantic.chemistry_electrode_conflict` also judges cell specs written with a synonym, as a warning, so a record 0.8.3 saved still loads and saves. In the JSON-LD, an electrode spec whose `active_material_kind` is an electrode basis synonym gets the electrode class of its label, and the material name `NCM523` maps to `LithiumNickelManganeseCobaltOxide532`. No schema, context term, seed or IRI changes.

### Added

- The controlled vocabularies take synonyms, other spellings that mean exactly a label. The chemistry synonyms are `lithium-ion` for `li-ion`, `sodium-ion` for `na-ion`, `NiMH` for `ni-mh` and `NiCd` for `ni-cd`. The positive electrode synonyms are `LiCoO2` and `LithiumCobaltOxide` for `lco`, `LiFePO4` for `lfp`, `LiMn2O4` for `lmo`, `NCM` for `nmc`, `NCMA` for `nmca`, and `NCM111`, `NCM622`, `NCM811` and `NCM523` for `nmc111`, `nmc622`, `nmc811` and `nmc532` (NCM lists the metals as nickel, cobalt, manganese, so NCM523 is NMC532). The negative electrode synonyms are `Li4Ti5O12` for `lto` and `Li` for `lithium`. A synonym validates with no warning about its spelling and types the JSON-LD like its label, where 0.8.3 warned `semantic.controlled_value_unmapped` and took no class from it. In `entity_type_map.json` (vocabulary file version 0.8.0) a synonym is an entry with `synonym_of` and a copy of its label's payload, so a reader that does not know the marker types it as the label. Label lists, the did-you-mean and a JSON-LD import give the label, never a synonym. No context term, seed or IRI changes.
- `battinfo values [field]` lists the labels of each vocabulary that validation checks (format, chemistry, the two electrode bases and cell configuration), with the synonyms and older spellings of each label, as a table or with `--format json`. `unknown` closes the lists of the fields that take it.
- Validation warns `semantic.seeds_as_written`, under every policy, when a cell spec's chemistry is a synonym as written. The JSON-LD gives such a cell the classes of its label, but its IRI is seeded from the chemistry as written, because the chemistry table frozen with battinfo 0.8.0 (`entities.CHEMISTRY_SEED_KEYS`) holds no synonym. So a cell spec written `lithium-ion` keeps the IRI 0.8.3 gave it and does not share one with the same cell written `li-ion`. A new cell spec written with the label shares it, and a cell spec already saved keeps its IRI when its chemistry is corrected. `ws.add`, `ws.load` and `battinfo.publish()` print the warning before the IRI is minted. A value that is a synonym only once its separators are hyphens, such as `Lithium ion`, gets the unmapped warning instead, as `Li ion` does. An electrode basis is no identity field, and its synonyms get no warning.

### Changed

- The `semantic.controlled_value_unmapped` message names `battinfo values <field>` where it pointed at the docs for the chemistry labels, and after the labels it lists for the other fields. A value the export reads as a synonym once its separators are hyphens, such as `Lithium ion`, is told the label to write. The property reference lists the synonyms of each chemistry and electrode basis label.
- `semantic.chemistry_electrode_conflict` also judges a cell spec whose chemistry or negative electrode basis is a spelling 0.8.3 did not map, such as a synonym, which 0.8.3 left unjudged with one unmapped warning (a full cell written `lithium-ion` with a `lithium` negative electrode, or `li-ion` with `Li`). Such a conflict is a warning under every policy, so a cell spec that 0.8.3 saved still loads and saves. Between the labels and older spellings 0.8.3 shipped (`semantic.VOCABULARY_KEYS_0_8_3`) it stays an error under the strict and publisher policies.
- An electrode spec whose `active_material_kind` is written as an electrode basis synonym, such as `LiFePO4`, `LiCoO2`, `LiMn2O4`, `NCM811`, `Li4Ti5O12` or `Li`, gets the electrode class of the label in the JSON-LD (`LithiumIronPhosphateElectrode` beside `PositiveElectrode`), where 0.8.3 gave it the polarity class only. The builders store the material kind's key, so this changes records written by hand or imported with the spelling.
- `material_map.json` (both copies) gains the alias `ncm523` for NMC532, so a material named `NCM523`, in an electrode coating or as a material spec without a kind, is typed `LithiumNickelManganeseCobaltOxide532` in the JSON-LD, where 0.8.3 gave the material spec `schema:ChemicalSubstance`.
- The README, the README of the contribution template and the question issue template link to the released documentation under `https://big-map.github.io/BattINFO/stable/`, where they linked to files on `main`. battinfo.org and its `llms.txt` link there in place of the `/dev/` build.

### Fixed

- The did-you-mean of the cell-spec `semantic.controlled_value_unmapped` warning no longer offers `nmc532` for an electrode basis written `NCM532`, whose NCM order (nickel, cobalt, manganese) names another grade. A grade written with two of its letters swapped gets no suggestion. The material kind vocabulary, which reads `ncm532` as NMC532, is unchanged.

## [0.8.3] - 2026-12-24

0.8.3 reports what a save leaves unmapped. `ws.save()`, the save functions and the CLI save commands report the validation warnings of the records they write, a new cell spec is checked before its IRI is minted, and the `semantic.controlled_value_unmapped` warning names the field and offers the label a spelling slip stands for. That warning, `semantic.controlled_value_superseded` and the two size-code checks give the path `cell_spec.<field>` where 0.8.2 gave `product.<field>`. Datasets validate against version 2 of the dataset schema, which adds `archived_at`, and `ws.submit()` refuses a dataset whose file URL downloads an archive or whose data or raw file is itself an archive, both of which 0.8.2 accepted. `ws.submit()` sends every record with its own JSON-LD, where 0.8.2 sent it for cell specs and parameter sets only. In the JSON-LD, times under PROV and Dublin Core terms are typed literals with the text under `@value`, and material, electrode and component records name the records context. `ws.quickstart()` starts with the steps that need no account or network. The v1 records context gains 26 terms and changes none, the 0.8.0 dataset schema keeps serving unchanged at its URL, and no seed or IRI moves.

### Added

- `docs/_static/identifier-test-vectors.json`, served with the documentation, gives the fields, the identity seed and the uid of each cell-spec case in `tests/test_golden_iris.py`, one seed outside ASCII in its composed and decomposed spelling with its uid, and the chemistry table that 0.8.0 froze for cell-spec seeds (`entities.CHEMISTRY_SEED_KEYS`). `tests/test_identifier_test_vectors.py` fails when the file differs from the golden table or the frozen table, and computes each uid from the digest as the policy words it. Section 5.1 of the identifier policy states that a seed is encoded as UTF-8 and that a uid is the low 80 bits of the first 16 digest bytes read big-endian, and section 5.2 gives a cell spec's seed as a string (IDENTIFIER_POLICY v1.6). No seed or IRI changes.
- A release of a publisher's vocabulary under `def/` may hold a JSON-LD context, `context.jsonld`, and JSON Schemas, `{name}.schema.json`, beside its `vocab.ttl` (IDENTIFIER_POLICY 6.6, 7.1 and 11, v1.5). `scripts/check_def_vocabularies.py` checks them, and `scripts/build_def_site.py` publishes them with the release.
- Version 2 of the dataset schema, at `https://w3id.org/battinfo/schema/v2/dataset.schema.json`, and datasets now validate against it (IDENTIFIER_POLICY 11.1, v1.4). It takes every record the 0.8.0 schema takes, and `archived_at` on each distribution besides. The 0.8.0 schema keeps serving unchanged at `schema/dataset.schema.json`.
- A distribution's `archived_at` names the archived copy of the same file, for a file a deposit keeps inside a zip archive. It is the archive's URL with the file's name in the archive as the fragment, for example `https://zenodo.org/records/123/files/data.zip#C01.bdf.parquet`, while `content_url` stays the URL of the file itself. The `Dataset` model carries it, the JSON-LD gives it as `schema:archivedAt` on the distribution, and both record contexts map it. It is the first term the v1 context gains since 0.8.0.
- The v1 records context and `records.context.json` map `ended_at` to `prov:endedAtTime` with no datatype, as `started_at` has none, so the Unix time a record stores stays a valid integer literal. They also map the test-condition keys `charging_c_rate` and `charge_c_rate` to ChargingCRate, `discharging_c_rate` and `discharge_c_rate` to DischargingCRate, `state_of_charge` to StateOfCharge, and `lower_voltage_limit`, `voltage`, `current`, `current_density` and `applied_pressure` to LowerVoltageLimit, Voltage, ElectricCurrent, ElectricCurrentDensity and Pressure. Each term applies wherever its key appears in a document, not only in a test's `conditions`. `initial_state_of_charge` has no term, because its class is also StateOfCharge and a record body that states both would give two values nothing tells apart; the export names the key beside the class. v1 also gains the class terms `ChargingCRate` and `DischargingCRate`, 13 terms in all. A JSON-LD processor dropped these keys before, and records the registry publishes gain the statements once it serves the updated v1 file.
- `charging_p_rate`, `discharging_p_rate` and `depth_of_discharge` are test conditions with EMMO classes (ChargingPRate, DischargingPRate and DepthOfDischarge), on test protocols and as-run on tests and measured quantities. A P-rate is given in W/Wh, which maps to WattPerWattHour. Depth of discharge is the charge ratio EMMO defines, discharged capacity over rated capacity, in `1` (UnitOne) or `%` (PercentUnit); a ratio of discharged energy to nominal energy is another quantity and does not belong under this key. The v1 records context and `records.context.json` map the three keys to the same classes, and v1 also gains the class terms `ChargingPRate`, `DischargingPRate` and `DepthOfDischarge`, 6 terms in all. The export gave these keys a ConventionalProperty with only the key as its label before, and on a protocol a `schema:PropertyValue` with the `publication.test_condition_unmapped` warning. A step setpoint under one of the three keys, which the export left out of the step before, is now a `hasControlParameter` of that class. The export writes the bare type terms `ChargingPRate`, `DischargingPRate` and `DepthOfDischarge`, so a document that names the hosted v1 context resolves them only once the hosted copy is re-synced with this release; serve the updated v1 file before publishing records that carry these conditions.
- The JSON-LD of a test record gives its `started_at` and `ended_at`, as `prov:startedAtTime` and `prov:endedAtTime` with the ISO text beside them in `schema:startTime` and `schema:endTime`. Only the deposit graph of `ws.zenodo()` had them. A time that is no date, such as one in milliseconds, is left out with a warning.
- A cell spec whose `chemistry` is not a recognised label, such as `NMC622 | Graphite`, carries it in the JSON-LD as a `schema:additionalProperty` with the `schema:propertyID` `chemistry`. The schema takes such a value as a literal, and the export dropped it. `ws.import_()` reads it back.
- The property reference lists the recognised `positive_electrode_basis` and `negative_electrode_basis` labels, with the electrode class and the battery class each gives.
- `ws.submit()` sends each record with its own JSON-LD as `resource.record_jsonld`, so the registry can serve the record's statements at its IRI. 0.8.2 sent it for cell specs and parameter sets only. A record that cannot be exported is refused before anything is sent. When the registry does not serve it, for instance because it is over the registry's size limit, the outcome says why in `jsonld_reason` and a note is printed. A record the registry already holds without its JSON-LD becomes a new version when it is sent again under a new `source_version`.
- A test is typed in the JSON-LD with the class of its `kind` beside `BatteryTest`, as a test protocol was already: a `capacity_check` is a CapacityTest, a `gitt` a GalvanostaticIntermittentTitrationTechnique. `rpt`, `calendar_ageing`, `ici`, `dcir` and `sem` gain a class for tests and protocols: ReferencePerformanceTest, StorageTest, ICI, DirectCurrentInternalResistance and ScanningElectronMicroscopy. The v1 records context gains the five terms; a document that names the hosted context resolves them once the hosted copy is re-synced. Kinds with no published class (`pitt`, the drive cycles, `field`, `characterization`, `other`) stay a plain BatteryTest. The kind is still given as `schema:additionalType`.
- A save returns the validation warnings of the record it writes. The result of `save_record` and of each `save_*` function, and each item of the `ws.save()` summary, lists them under `warnings`, each with `code`, `path` and `message`, and `PublishResult` gains a `warnings` field. `ws.save()` prints them under the record's line, or one line per code when more than ten records carry warnings. The CLI save commands print them with `--format table`, as `battinfo publish cell-spec` does with `--format text`, and their JSON output carries them. `save_batch()` counts them per code in `warnings_by_code`, and `bulk_save_session()` prints one line per code when it ends, unless it is opened with `report_warnings=False`. A save used to keep only the errors of its validation, so a chemistry, electrode basis or unit with no mapping was saved without a message. A warning still never stops a save, and no severity, stored value or IRI changes.
- A new cell spec is checked when it is authored, before its IRI is minted. `ws.add("cell", spec=...)` with a new `CellSpec`, `ws.load()` of a cell-spec draft and `battinfo.publish()` run the controlled-value checks (format, chemistry, electrode bases) and the unit checks on the spec, and print what they find under the spec's name. `ws.add`, `ws.load` and a `publish()` to a local folder close with a line on how to correct a value. Nothing is refused there; the save validates the record as before. `CellSpec(...)` runs none of these checks, and a spec the session already holds is not checked again.

### Changed

- `ws.quickstart()` saves and then deposits with `ws.zenodo()`, which leaves a draft, and submits with `ws.publish()` as a separate last step for readers who have a registry key. `ws.setup()`, `ws.login()`, `ws.submit()`, the troubleshooting page and tutorials 3 and 6 state that registry publishing is by invitation during the soft launch and that a Zenodo deposit needs no registry key, and no longer point at a key-request page.
- `record_to_jsonld` gives a material, electrode, separator, current collector, electrolyte or housing record, and its spec, the records context (`https://w3id.org/battinfo/context/records/v1.json`), as every other record has. They named the EMMO domain-battery context, which the registry does not read. The statements are the same, except that a whole number under `hasNumberValue` expands to an `xsd:double`, as in other records, where it was an `xsd:integer`.
- The `semantic.controlled_value_unmapped` warning names the field as `CellSpec` takes it, offers the label a spelling slip stands for (`Li-ino` gets `li-ion`, `graphit` gets `graphite`), lists the labels of `positive_electrode_basis`, `negative_electrode_basis` and `format`, and says what the JSON-LD export does with the value. A value the export already reads as a label, such as `hard carbon` for `hard-carbon`, is told the label to write. This warning, `semantic.controlled_value_superseded` and the two size-code checks give the path `cell_spec.<field>` where they gave `product.<field>`, the size-code messages say `size_code` and `format` where they said `sizeCode` and `cellFormat`, and `build_index` reports a record with no id as `missing cell_spec.id` or `missing test_spec.id`. Codes and severities are unchanged.
- Times under PROV and Dublin Core terms are typed literals in the JSON-LD, `xsd:dateTime`, or `xsd:date` for a plain date: `dcterms:created`, `dcterms:modified`, `dcterms:issued`, `dcterms:date`, `prov:generatedAtTime`, `prov:startedAtTime` and `prov:endedAtTime`, in a record's export and in a deposit. They were plain strings, which a SPARQL filter cannot compare with a date. A reader of the JSON finds the text under `@value`. The schema.org terms keep the ISO text as a plain string. `prov:generatedAtTime`, and the `schema:dateModified` a descriptor's provenance gives, end in `Z` where they ended in `+00:00`.
- A `charging_c_rate` or `charge_c_rate` condition on a test or a measured quantity is typed ChargingCRate in the JSON-LD export, and a `discharging_c_rate` or `discharge_c_rate` condition DischargingCRate. Both are subclasses of CRate, which the export gave all four keys before.
- On a test protocol, a `charging_c_rate` or `charge_c_rate` condition is typed ChargingCRate and a `discharging_c_rate` or `discharge_c_rate` condition DischargingCRate, the classes a test's as-run condition takes. On a protocol, `C` or `A/Ah` is the unit AmperePerAmpereHour; on a test, `C` stays text (`schema:unitText`). The export gave them a `schema:PropertyValue` with the `publication.test_condition_unmapped` warning before. A step setpoint under one of these keys, which the export left out of the step, is now a `hasControlParameter` of the same class. A protocol now writes the bare type terms `ChargingCRate` and `DischargingCRate`, which v1 gained after 0.8.2, so a document that names the hosted v1 context resolves them only once the hosted copy is re-synced with this release; serve the updated v1 file before publishing protocols that carry these conditions.
- Validation flags a dataset file whose `content_url` downloads an archive (zip, tar, 7z or rar, by its file name, a whole-record archive endpoint or its `encoding_format`) or points into another download with a fragment, and a dataset that is not a collection whose `access_url` downloads an archive. The code is `semantic.file_url_is_archive`. It is an error under the publisher policy, so `ws.submit()` refuses such a record, and a warning under the default, strict and ingest policies, so local work, imports and `ws.save()` carry on. Local files are left to the existing submit check. The synthetic dataset example `nns1` now shows `archived_at`.
- A dataset whose data or raw file is itself an archive (`ws.add("test", data="C01.zip")` or `raw="C01_raw.zip"`), which 0.8.2 deposited and submitted, is now refused by `ws.submit()`. `ws.publish(zenodo=True)` refuses it before anything is uploaded or deposited, so no DOI is minted for records the registry would refuse, and `ws.zenodo()` deposits it with a warning.
- `ws.quickstart()` and the flow in `docs/workspace-authoring.md` start with converting, describing and saving, which need no account and run without a network, and end with two optional online steps, the Zenodo deposit and then, with a registry key, `ws.login()` and `ws.publish()`. The recipe gains `ws.export()` after `ws.save()`, and the hint `ws.save()` prints offers `ws.export()` first.

### Fixed

- The error for an unknown material kind names `battinfo.materials.material_kind_keys()`. It named `battinfo.material_kind_keys()`, which does not exist. The `save_cell_spec` docstring states what an identical re-save does under each mode, and the issue chooser links to the new-term forms of EMMO domain-battery and domain-electrochemistry.
- `record_to_jsonld` no longer raises on a dataset or provenance time in milliseconds. The time is left out with a warning that names it, as `ws.zenodo()` does.
- A string of four, six, seven or eight digits given as a time, such as `2026`, is kept as text. It was read as seconds since 1970.
- A quantity's `value_text` given beside a number, such as an as-run test condition `{"value_text": "room temperature", "typical_value": 25, "unit": "degC"}`, is no longer dropped from the schema.org layer of the JSON-LD. The `schema:PropertyValue` of an as-run test condition and the `schema:valueReference` qualifier of a condition on a declared value now carry the text as `schema:description` next to the number in `schema:value`; before, they kept only the number. For an as-run condition the EMMO node already carried the text as `hasStringValue`. A text-only quantity keeps its text in `schema:value` and gains the same text as `schema:description`, so these nodes and a record body both give the text through `schema:description`. Two cases get no `schema:description` in the export: a `voltage_reference`, whose text stays the `schema:value` of its PropertyValue beside the typed reference-electrode node, and an as-run condition given as a bare string (`atmosphere: "argon"`) rather than a quantity, whose PropertyValue keeps the string as `schema:value` only. The v1 records context and `records.context.json` map `value_text` to `schema:description`, and the term applies wherever `value_text` appears in a record body, not only in conditions; a text-only quantity such as `cycle_life: {"value_text": ">1000", "unit": "count"}` expands to `schema:description` with no `schema:value`. `typical_value` still has no context term, because the schemas let a quantity carry `value` too and the two would land on one `schema:value`. The `property` PropertyValues of equipment specs, equipment and channels go through the same function and gain `schema:description` too.
- The Zenodo record of each release names the EU grants behind BattINFO, BIG-MAP (957189), DigiBatt (101103997) and BATTERY 2030+ CSA3 (101104022). Zenodo refused to archive v0.8.0, v0.8.1 and v0.8.2 because the record belongs to the BIG-MAP project community of its EU Open Research Repository, which requires the BIG-MAP grant, and Zenodo reads no funding from `CITATION.cff`. `.zenodo.json` now carries the metadata Zenodo takes, and a test keeps it in step with `CITATION.cff`.
- The addresses of the earlier ontology documentation on GitHub Pages (`about.html`, `getstarted.html`, `tools.html`, `examples.html`, `contribute.html`, `faq.html`, `resources.html`, `battery.html` and `pages/battinfo.html`) answer with a redirect page. They returned 404. The class index leads to domain-battery's, the other pages to the matching page of the stable documentation.

## [0.8.2] - 2026-11-27

0.8.2 lets a parameter set and each of its claims name what they are based on, in version 2 of the parameter-set schema at its own URL, and a registry submission of a cell spec or a parameter set now carries the record's own JSON-LD. The 0.8.0 schemas keep serving unchanged at their URLs, and no published IRI moves.

### Added

- A registry submission of a cell spec or a parameter set, from `ws.submit()` or the curated cell-spec path, carries the record's own JSON-LD (`record_to_jsonld` with its default context) as `resource.record_jsonld`, beside `semantic_payload`, so the registry can serve the record's statements at its IRI. An IRI the registry holds in the old form is sent in that form there too. `ws.submit()` refuses a record that cannot be exported before anything is sent. Other resource types are unchanged, and the registry intake package that the `battinfo push` batch path writes does not carry the export.
- Version 2 of the parameter-set schema, at `https://w3id.org/battinfo/schema/v2/parameter-set.schema.json`, and parameter sets now validate against it (IDENTIFIER_POLICY 11.1, v1.3, ruling of 27 November 2026). It takes every record the 0.8.0 schema takes, and `is_based_on` besides. A schema whose accepted documents change is published under `schema/v2/` with the same file name, only a changed schema appears there, and the shared modules keep their URLs. The 0.8.0 schema keeps serving unchanged at `schema/parameter-set.schema.json`, so no schema URL changes what it accepts. A schema under `v2/` is frozen like any other from the first release that contains it, and where its next version goes is part of the 0.9 layout.
- Parameter-set records take `is_based_on`, the list of URIs a dataset record already has, at two levels. On the parameter set it names what the whole set was built from, and on a claim (in `claims` or in a part's `claims`) what that one value was computed from. Entries are genome record IRIs or outside URIs such as a DOI URL. `create_parameter_set`, `save_parameter_set`, `ws.add("parameter_set", ...)` and a BPX import's `to_parameter_set` take it, a bare string counts as one URI, and the field never enters the IRI. The JSON-LD gives each entry as a `schema:isBasedOn` reference on the parameter-set node or on the claim's node. A record that names itself in `is_based_on` gets `semantic.parameter_set_based_on_itself`, a warning under the default policy and an error under strict and publisher.

## [0.8.1] - 2026-11-26

0.8.1 is a patch release. A BPX file's top-level `Metadata` and `@context` no longer enter a parameter file's fingerprint (IDENTIFIER_POLICY 6.3, policy v1.2), and no published IRI moves.

### Changed

- A parameter file's fingerprint (`parameters_sha256`, and so its IRI) leaves out a top-level `Metadata` node and `@context` in the file, because they describe the parameters and are not part of them (IDENTIFIER_POLICY 6.3, revised 26 November 2026). Adding or correcting a file's metadata keeps its IRI. No published parameter file and no file in this repository has either key, so no IRI moves. A record that 0.8.0 saved from a file that has them keeps its IRI when a record of the same source bytes is saved into that folder again; a 0.8.0 record without a source entry, or a copy of the file in other bytes, is not matched. `battinfo.interop.legacy_bpx_content_digest` gives the fingerprint 0.8.0 took, from which its IRI derives. The registry keeps the first copy of a file, so a copy that changes only its metadata resolves to the bytes first published.
- The BPX import no longer lists `Metadata` and `@context` under `not_imported`. It warns that the metadata stays in the source file and is not read into the record.
- `check_bpx` gives the official parser the file without `Metadata` and `@context` when that parser does not know them (bpx 1.1 and earlier refuses both), and says so in the check's detail. A runnable copy is compared with the conversion of its source by fingerprint, so its own `Metadata` and `@context` do not count.

### Fixed

- A layout conversion (`upgrade_bpx`, `battinfo._bpx_layout.to_v1_layout`) no longer lowers the version a file declares. A v0.x-layout file that declares BPX 1.2.0, say, keeps 1.2.0, where it came out as 1.1.0. `to_bpx` still writes the version given as `bpx_version=`, a lower one included.

## [0.8.0] - 2026-11-23

0.8.0 is the first release of `battinfo` on PyPI. It describes battery data as records that validate against JSON Schema, convert to JSON-LD typed with EMMO classes, and carry stable `https://w3id.org/battinfo/` IRIs, and it publishes them to Zenodo and to the BattINFO registry. Its 22 record types run from materials, electrodes and the other cell components to cells, test specs, tests, equipment, datasets and parameter sets. The workspace (`battinfo.workspace()`) takes raw cycler files to validated records, a Zenodo deposit and the registry review queue, and `battinfo.registry.Registry` reads published records and data files back. Version 0.7.0 was never tagged or uploaded, so 0.7.x users installed it from a Git checkout; the notes below are written for them.

It needs Python 3.11 to 3.14 and is tested on Linux and Windows. `pip install battinfo` installs the core, which validates, converts and publishes, SHACL checks included. The extras add data files (`tabular`), cycler-file conversion and plots (`processing`), RO-Crate checks (`publish`) and R2 storage (`storage`).

### Highlights

- **IRIs come from what a record is.** A record's uid is hashed from its identity fields, so saving the same thing again, from any folder, gives the same uid, and 0.8.0 settles those rules before the first public release. Free text in an identity is normalised (whitespace, Unicode NFC), a cell spec's chemistry enters as its vocabulary key, a test is one run of a cell, kind and protocol, and the batch path mints a cell that has a serial number and no batch id as the workspace does. An IRI a record already has is never minted again, and a later change to a seed keeps every IRI minted under the old one findable.
- **A record IRI has two forms.** Under the IRI ruling of 22 October 2026, a new workspace and a save outside a workspace mint `https://w3id.org/battinfo/id/1001/{segment}/{uid}`, where 1001 is the prefix of the Battery Genome registry. A workspace made before this release keeps `https://w3id.org/battinfo/{segment}/{uid}`. Both forms of one uid are one record, and a uid never depends on the form. A publisher with a prefix of its own, such as Battery Data Commons with 1002, can release a vocabulary under `def/`.
- **Publishing checks before it sends.** `ws.zenodo()` leaves a draft unless `publish=True`, and checks a draft's deposit graph, data files and SHACL shapes before anything reaches Zenodo. pyshacl is a core dependency, and the publisher policy fails closed when the shapes cannot run. A deposit keeps same-named files apart, states each file's checksum, keeps the sandbox and production apart and takes its creators from the workspace. `ws.submit()` sends records to the registry review queue, and reports an IRI that another publisher holds instead of retrying it. Both calls first ask the registry about each IRI minted under `/id/1001/`, and a record it already holds in the old form keeps that IRI.
- **A Zenodo deposit is packed and described as you ask.** With `bundle=`, `ws.zenodo()` zips every data file into one archive or deposits each file as itself, where the default zips a deposit of more than 90 data files by test kind. `extra_files=` adds files that document the deposit, such as a README. The access right, the embargo date, the version, the publication date and related identifiers go on the Zenodo form.
- **JSON-LD with defined classes and units.** `record_to_jsonld` checks every `@type` against the document's own context, for every record type. Numbers are typed `xsd:double` in documents that use the records context, percentages use the `PercentUnit` unit, specific and areal capacities, conductivities and pressures get EMMO unit IRIs, and the declared chemistry decides a cell's battery classes. The v1 records context was checked term by term against the pinned ontologies (domain-battery 0.21.0, domain-electrochemistry 0.39.0, EMMO 1.0.2) and corrected before release.
- **The record contract is frozen.** From this release the v1 records context only grows: no term changes or disappears, which `scripts/gen_context.py` and a snapshot test enforce. A served schema changes in place only in its descriptions. What changed in place before the release is listed in [the erratum to section 11.1 of IDENTIFIER_POLICY.md](https://github.com/BIG-MAP/BattINFO/blob/v0.8.0/IDENTIFIER_POLICY.md#erratum-changes-made-in-place-before-080).
- **Quantities hold numbers.** A quantity's `value` takes a number only and text goes in `value_text`. Units are checked with their case and their dimension, and older records are migrated as they are read.
- **BPX parameter files are records.** A BPX file becomes one parameter-set record, addressed by the SHA-256 of its canonical JSON, and `to_bpx` exports it back. Parameter sets mint under `dataset/`.
- **Published data can be read back.** `battinfo.registry.Registry` lists and fetches records, downloads data files with checksum checks and loads them as DataFrames. It is provisional in 0.8.
- **Dataset collections and a chemistry vocabulary.** A dataset collection groups datasets into a DCAT dataset series. `chemistry` takes 33 labels in two levels, each mapped to its domain-battery class.
- **Safer defaults.** Credentials stay in their workspace and no longer reach the environment, files that hold secrets are readable by their owner only, `--force` and `force=True` delete only folders BattINFO created, and the CLI batch path uploads to the Zenodo sandbox only.
- **The example data is checked.** Every packaged example passes strict validation in CI, and the A123 ANR26650M1-B flagship and the Energizer CR2032 library record now hold what their data sheets say.

### Upgrading from 0.7.x

- **Install from PyPI.** `pip install battinfo` on Python 3.11 to 3.14, with `battinfo[tabular]` for data files or `battinfo[processing]` to convert cycler files. pandas, pyarrow, openpyxl and rocrate moved out of the core into the `tabular` and `publish` extras, and pyshacl and PyYAML moved in.
- **Use the new names.** The record classes are `CellSpec`, `Cell`, `TestSpec`, `Test` and `Dataset`. `CellSpecification` and `BatteryCellSpecification` are now `CellSpec`, `CellInstance` and `BatteryCell` are now `Cell`, `TestProtocol` is now `TestSpec`, and the five classes replace the `*Input` classes. `battinfo.Workspace` gives way to `battinfo.workspace()`, and names that left the top level import from their own module (`from battinfo.api import build_index`). The old names still import, with a `DeprecationWarning`, until 0.9.0.
- **Save your records again.** Older keys such as `co_type` and `solvent_mixture` still load and are written in their new form. Text in a quantity's `value` moves to `value_text` when `ws.load()`, `ws.import_()` or an upsert reads it. Material, electrode and the other component specs mint under `spec/`, and the old `material-spec/` and `electrode-spec/` IRIs are still accepted as references. Strict validation now also refuses a unit in the wrong case where it changes the magnitude (`MV` for `mV`) and a current given in `C`, the C-rate.
- **Pin the IRIs you have published.** Some identity seeds changed, as listed under the next heading. A cell spec or test already saved in the folder you save to keeps its IRI. Anywhere else, pass the published IRI as `iris=[...]` on `ws.add("cell")`, `iri=` and `dataset_iris=[...]` on `ws.add("test")`, `id=` on the `create_*` builders, an `id` in a draft, or `--iris` on `battinfo batch init`. A `uid=` pin keeps the uid only, so the IRI takes the form the workspace or `base=` gives it.
- **Expect record IRIs in two forms.** A workspace made before this release keeps minting `https://w3id.org/battinfo/{segment}/{uid}`, and a new one mints `https://w3id.org/battinfo/id/1001/{segment}/{uid}` with the same uids. Either form of a uid is read as the same record. To mint the old form in a new workspace, pass `base="https://w3id.org/battinfo/"` to `battinfo.workspace()`.
- **Read credentials through the workspace.** Opening a workspace no longer copies `.battinfo/credentials` into `os.environ`. Ask `ws.has_credential(...)` or `ws.credentials_status()`, and export the values yourself for code outside the workspace, such as `battinfo.registry.Registry()`.
- **Publish single records with their own function.** `battinfo.publish()` takes a `CellSpec`. Save a `Cell`, `TestSpec`, `Test` or `Dataset` with `save_cell_instance`, `save_test_spec`, `save_test` or `save_dataset`, or through the workspace.
- **Upload batches to the Zenodo sandbox, or publish through the workspace.** `battinfo batch upload` and `battinfo push` now upload to the Zenodo sandbox only, so they need `--sandbox` and a sandbox token. Publish to zenodo.org with `ws.zenodo()`; uploads to zenodo.org from the batch path return in 0.8.1.
- **Get JSON-LD from `battinfo.record_to_jsonld`.** `battinfo.transform.to_jsonld` and `battinfo map` refuse the record types they never mapped, and `battinfo map` defaults to the `domain-battery` target now that the Battery Pass target is gone.

### Breaking and behaviour changes

- **Some IRIs move.** A record minted from its fields gets a new IRI when free text in its identity has leading, trailing, repeated or non-space whitespace, or decomposed characters; when it is a cell spec whose chemistry is not spelled as its vocabulary key, such as `Li-ion` or the alias `li-primary`; when it is a material or electrode spec lifted out of a cell spec, or saved without an id with an alias or no kind; when it is a cell with a serial number and a different name in the publication package; when `battinfo batch init` or `battinfo batch add` mints it; and when it is a test, on every path, because a test is now seeded from its cell, kind, protocol and run. Records seeded from a moved record move with it, so dataset IRIs move with their test. A scan of the published records on 13 October 2026 found nothing that the whitespace, publication-package or batch-path changes move; four published cell specs mint differently because of their chemistry spelling, and the changelog names them. Earlier in this cycle the seeds of a cell with both a name and a serial number, and of a dataset made from a local file, changed too.
- **New records mint under `https://w3id.org/battinfo/id/1001/`.** A workspace, batch folder or contribution folder made with this release mints `https://w3id.org/battinfo/id/1001/{segment}/{uid}`, and so do the `save_*` and `create_*` functions unless `base=` names another base. A folder made before keeps `https://w3id.org/battinfo/{segment}/{uid}`, and no IRI that exists moves. The uid is the one the record had before, so the two forms name one record.
- **A submission or a deposit asks the registry about each new IRI first.** Before `ws.submit()`, `ws.zenodo()` or `ws.publish()` sends anything, each IRI minted under `/id/1001/` is looked up in the registry, and a record held there in the old form keeps that IRI in every record that names it. When the registry cannot be asked, the call stops and names the IRIs, unless it is given `allow_unchecked_iris=True`. A new workspace opened with `registry_url=None` has no registry to ask, so its `ws.zenodo()` needs that option.
- **Parameter sets mint under `dataset/`.** Claim batches and parameter files get `dataset/` IRIs with new uids. The 18 published under `spec/` are republished, superseding the old records, and a local `spec/` parameter set still loads, with a warning that `ws.submit()` treats as an error.
- **A quantity's `value` is a number.** The record schemas refuse text in `value`; put it in `value_text`. Reading a record moves it there, with a warning, and the registry refuses it once it serves the 0.8.0 schemas. The published corpus held no such value when it was scanned on 13 October 2026.
- **A dataset's table group lists its tables under `tables`.** The schema asked for `table` while battinfo writes `tables`, so no table group it wrote could be saved. A record that another client wrote with `table` no longer validates against the schema, though battinfo still reads it and writes `tables`.
- **An organization can carry the IRI of its organization record.** In dataset, cell, test and test-protocol records it takes `id`, as it already did in the other schemas. `battinfo.Dataset` keeps a valid `id`, which it used to drop, and refuses any other with a `ValueError`.
- **Units are checked with their case and their dimension.** A unit that swaps milli and mega, such as `MV` for `mV`, is an error under the strict policy, a current in `C` is refused, and `specific_energy` takes `Wh/kg` only. Nine more cell-spec properties check their units. Other case variants, such as `ah`, pass with a `semantic.unit_unmapped` warning. In a test protocol the unit `C` is the C-rate unit on a C-rate only, and on a temperature, a duration or any other quantity it stays as text with the same warning.
- **Strict saves refuse more.** `ws.save()` validates under the strict policy, which now refuses a Unix time in milliseconds (`semantic.timestamp_out_of_range`), a negative electrode that contradicts the chemistry (`semantic.chemistry_electrode_conflict`) and a `@type` the document's context does not define (`jsonld.type_term_unknown`). `record_to_jsonld` raises on an undefined `@type` for every record type, and `ws.export()` skips that record with a warning.
- **The JSON-LD of published records changes when the registry renders them again.** Terms of the v1 records context were corrected in place before this release: `degC`, which named the programming language C, the open-circuit voltage temperature coefficient, the nominal charging and discharging currents, the rated and typical energies, `%`, `WattPerLitre`, the test relations `hasTestObject`, `hasTestEquipment` and `cell_id`, `ambient_temperature`, `id` (now `schema:identifier`), `active_material_spec_id` and the datatype of numbers. The RDF of every published test changes with the test relations.
- **The declared chemistry decides a cell's battery classes.** An electrode basis adds its battery class only where the class fits the chemistry, so a cell spec whose chemistry is free text, such as `LFP`, loses the classes its electrode bases added; set the vocabulary key (`li-ion`) to keep them. An LNMO electrode is now a `MetalOxideElectrode`, a current cutoff a `LowerCurrentLimit` or `UpperCurrentLimit`, and a percent value has the unit `PercentUnit`.
- **The workspace reuses what it holds and matches labels exactly.** Running the same `ws.load()` or `ws.add()` cell twice returns the record the session already holds, and a record that pins another record's IRI raises `ValueError`. A cell label must match a serial number or name exactly, several matches raise with every candidate listed, and a cell found in the registry is printed with its publisher. A label belongs to the cells of one spec, so cells of two specs can both be `C01`, and `ws.add("test", cell="C01")` then raises `ValueError` and asks for the cell object or its IRI.
- **`ws.import_()` reads back what a deposit says.** A test with several data files comes back as one test under its IRI. A cell spec's chemistry, electrode bases and cell configuration come back from its classes, and units come back as their symbols (`°C`, `kW`).
- **`--force` and `force=True` delete only folders BattINFO created.** They refuse the root of a drive, the home and current folders and any folder that holds one of them, a folder that holds or lies inside a file the command reads, a folder a manifest names outside its workspace, and a non-empty folder BattINFO did not create. A folder built by 0.7 or 0.8 is recognised by its layout, so `--force` still rebuilds it.
- **`battinfo.publish()` takes a cell spec and names its parameters.** Its parameters are keyword-only, and an unknown keyword raises a `TypeError` that names it. Passing a `Cell`, `TestSpec`, `Test` or `Dataset` raises a `TypeError` that names the `save_*` function to use.
- **A Zenodo deposit is checked before it exists.** `ws.zenodo()` checks a draft as it checks a publish, and refuses a deposit without creators, with metadata Zenodo rejects, or with files hosted on R2 unless `archive_hosted_files=True`. A sandbox deposit never writes its DOI or file URLs into records, and `ws.submit()` records a DOI only from a deposit published on zenodo.org that holds the record.
- **The CLI batch path uploads to the Zenodo sandbox only.** `battinfo batch upload` and `battinfo push` need `--sandbox` and a sandbox token. Publish to zenodo.org with `ws.zenodo()`.
- **Battery Pass output is withdrawn.** The `batterypass` mapping target and validation profile are removed, and `battinfo map` exits 2 and writes nothing for a record it cannot map, where it used to write an empty document. The profile schema stays at its URL, marked withdrawn.
- **`battinfo import-protocol --uid` takes a dashed uid only.** A malformed uid is refused with a usage error, where it used to end up in the record's IRI.
- **Dependencies.** The core needs pydantic 2.11 or later and rdflib 7.6 or later, and pyshacl 0.40.1 holds rdflib below 8. `battinfo[processing]` installs the batterydf converter from PyPI.

### Deprecations removed in 0.9.0

Each of these warns with a `DeprecationWarning` that names its replacement and says it is removed in 0.9.0.

- **`battinfo.Workspace`.** Use `battinfo.workspace()`.
- **The retired class names.** `CellSpecification`, `BatteryCellSpecification` and `CellSpecificationInput` resolve to `CellSpec`; `CellInstance`, `BatteryCell` and `CellInstanceInput` to `Cell`; `TestProtocol`, `TestSpecInput` and `TestProtocolInput` to `TestSpec`; `TestInput` to `Test`; and `DatasetInput` to `Dataset`.
- **Names off the curated top level.** Functions and classes such as `battinfo.build_index`, `battinfo.load_publication`, `battinfo.ValidationReport`, `battinfo.SpecValue` and the per-family component builders still resolve at the top level; import them from the module the warning names.
- **The keyword form `publish(cell_spec=..., cell_instance=..., test=..., dataset=...)`.** Call `battinfo.publish_publication_package(...)` instead.

Also deprecated, with no removal release set: the chemistry aliases `li-primary`, `alkaline` and `znmno2` (validation names the label to use), `salt.cation` and `salt.anion` on electrolyte specs, `material_spec.electrode_polarity` and `material_spec.material_class`, the `directory=` arguments of the `query_*` functions (pass `source_root=`), and parameter sets minted under `spec/`, which `supersede_parameter_set()` replaces.

### Known limitations

The gaps known at release are listed, each with the release it is planned for and a way around it where there is one, under [Known limitations in 0.8.0](https://github.com/BIG-MAP/BattINFO/blob/v0.8.0/docs/scope.md#known-limitations-in-080). The ones most users will meet: a record's w3id IRI serves the record body expanded with the v1 context, not the EMMO model that `record_to_jsonld` writes (planned for 0.9); lab labels such as `C01` are not scoped to a lab until 0.9; `battinfo dataset` is experimental, and the CLI batch path uploads to the Zenodo sandbox only until 0.8.1; material specs for Na-ion, Li-S and solid-state materials fail validation until 0.8.1 adds their kinds; and Python 3.15 is not supported yet.

Every change in this release is described in detail in the [changelog](https://github.com/BIG-MAP/BattINFO/blob/v0.8.0/CHANGELOG.md).

### Added

- **A BPX file is one parameter-set record, addressed by its parameters.** `from_bpx_parameters(path).to_parameter_set(...)` turns one BPX file into one record that holds every value of the file, grouped by part: `cell`, each electrode's material part (OCP, diffusivity, stoichiometry window) and electrode part (thickness, porosity), `separator`, `electrolyte` and `state`. The Cell and State blocks are claims now as well, read the same from the v0.x layout and from the v1 `State` block, and `model_context.layout` (`v0` or `v1`) records which layout the file actually uses, since a file declaring BPX 1.0 may keep the v0.x one. The parameter vocabulary goes from 0.1.0 to 0.2.0 for this: a `state` scope, keys for the Cell and State values (nominal capacity, both cut-offs, the electrode area of one electrode pair and the pair count, volume, lumped density, specific heat capacity and thermal conductivity, reference, initial and ambient temperature, initial state of charge, heat transfer coefficient) and `ocp_hysteresis_decay_constant`, and a BPX mapping may name the BPX unit when it differs from the canonical one. A single-phase electrode's `OCP (lithiation) [V]` and `OCP (delithiation) [V]` tables are `ocp` curves with their `branch`. The `User-defined` block rides the record verbatim as its `annex`. What the record does not model yet (blended-electrode `Particle` blocks, initial hysteresis state, `Degradation`, `Validation` curves, unknown fields) is named in a warning and listed by BPX path in the record's new `not_imported` field. The caller says which cell the file describes, with exactly one of `cell_spec_id`, `cell_instance_id` or `virtual_cell=True`: the importer never guesses and creates no cell record, and a cell spec made for a new cell gets its identity only, since the file's cell numbers stay on the parameter set. The record's uid derives from the SHA-256 of the file's RFC 8785 canonical JSON, stored on the record as `parameters_sha256`, so a re-indented or CRLF copy, or one written by another JSON library that spells `1.0` as `1`, lands on the same IRI and any changed value mints a new one; the record validator refuses an `id` the fingerprint does not give under every policy (IDENTIFIER_POLICY 6.3, amended). The canonicaliser is vendored in `battinfo._jcs`, which also parses files strictly: a repeated key is refused with its path (JSON parsers disagree on which value counts), a UTF-8 byte order mark is skipped, and a number too large for a double or a NaN is refused in those words. A part's `phase` (reserved for blended electrodes) is allowed on material parts only. `ws.add("parameter_set", record=...)` queues a ready-built parameter-set record of either flavour, so `ws.save()` and `ws.submit()` publish it like any other record. A corrected file is a new record that names the old one in the new `supersedes` field (`to_parameter_set(supersedes=...)`, `dcterms:replaces` in JSON-LD). `query_parameter_sets` and `collate_claims` read the parts, so a search by material finds a file's material parts next to the literature claim batches. In JSON-LD the parts are blank `schema:Dataset` nodes under `schema:hasPart` and the fingerprint is a `schema:identifier`. Every claim node, in parts and in claim batches, names its parameter key in `schema:propertyID`, so `electrode_area` and `external_surface_area`, both an `Area`, stay apart in RDF. Seven of the new keys type as published EMMO classes (SpecificHeatCapacity, ThermalConductivity, ThermodynamicTemperature for the reference and initial temperatures, StateOfCharge, SurfaceCoefficientOfHeatTransfer, NumberOfEntities). `ambient_temperature` and `ocp_hysteresis_decay_constant` have no published class yet, so their claims are typed by value basis alone and validation warns `semantic.property_unmapped`; both are on the upstream list. The property reference lists the keys that are parameter-set claims only in a section of their own instead of as cell-spec properties. The five FaradayInstitution/BPX examples (MIT, (c) 2022 University of Oxford) ship as five such records, marked `virtual_cell` and with their source pinned to a commit of that repository. The how-to [Publish a BPX parameter file](docs/howto/publish-a-bpx-parameter-file.md) walks through it.
- **A parameter-file record carries its file, and the file is checked.** The file rides the record under `distributions`: exactly one `source`, checked against the bytes the parameters were read from, at most one `runnable` conversion, and any number of `mirror` copies of the same bytes, all on https, with checks named `bpx_parse` or `simulation_smoke`. `bpx_file_distribution` builds an entry from a file. A runnable copy needs `runnable_file=`: its sha256 must be its entry's checksum and its parameters those of `upgrade_bpx` applied to the source, so it can only be the source's layout conversion. `upgrade_bpx` rewrites a file in the v0.x layout (a 0.x file, or one that declares BPX 1.0 or later and keeps the old fields, as the BattMo export of Schmitt et al. 2026 does) in the v1 layout. It moves the fields BPX 1.0 relocated and adds the State values the bpx package's own migration adds when a file has none (initial state of charge 1, the ambient temperature from the reference temperature or 298.15 K, the initial temperature from the ambient one), naming each in its changes and in `conversion_note`; the lumped thermal conductivity moves to `User-defined`, where the bpx package drops it. The conversion is one standard-library module, `battinfo._bpx_layout`, which the registry vendors to check runnable copies. `check_bpx` records whether the official `bpx` parser accepts a file, with every parser warning in full and first. `to_bpx(record)` rebuilds the BPX document from the parts, at the file's own version or at `bpx_version=`, in that version's layout; a record whose `model_context.layout` is `v0` exported at 1.x goes through the same conversion, so the FaradayInstitution hysteresis example exported at 1.1.0 now gives PyBaMM the original's 1C capacity (12.254 Ah, where the missing initial state of charge gave 13.139 Ah). A value in another unit than BPX states is converted, a curve's x axis included, or the export raises `ValueError` naming the claim, as it does for a curve tabulated against another quantity than its BPX field and for an OCP branch at a 0.x version. `Header.BPX` is written as a string. The result's `complete` is false and its warnings say so when the document lacks a value the source file held (`strict=True` raises instead), and when the `bpx` package is installed its verdict on the document is in the warnings. An input that is neither a parameter-file record nor a cell spec raises `TypeError`; a registry resource JSON is unwrapped. On the eleven single-phase BPX files in our test corpus the official parser accepts the result and Parameterisation and State come back value for value. The record validator holds the file rules (a runnable naming its source, a mirror carrying the source's checksum, each part once) as errors under every policy. A parameter file without a source is fine for local work, a warning under `strict` and an error under `publisher`, so `ws.submit()` refuses it before sending anything. A record that is neither flavour gets a message saying what is missing or misplaced instead of a dump of the record, and a distributions count error names the role. In JSON-LD each file is a `schema:DataDownload` with `dcterms:conformsTo` and `schema:sha256`, and a conversion points at its source with `prov:wasDerivedFrom`.

- **Research titles lead with their source.** `battinfo.naming.title_for()` takes `source=` (author and year), so a title reads `Flores 2026 graphite AQ-1 electrode spec` and stays distinguishable among many graphite records. A common-word subject loses its capital after the source; abbreviations keep theirs. Products keep their manufacturer-and-model titles, and a collection's label names its source.

- **`ws.add("test", data=...)` can put its datasets in a collection.** `series_id=` takes the collection's dataset IRI (`https://w3id.org/battinfo/dataset/...`) and sets it on every dataset made from `data=`, so members whose data files are on disk no longer have to be written with `battinfo.Dataset` and `battinfo.save_dataset`. The IRI form is checked before anything is created, and `series_id=` without `data=` is refused. Membership is not identity: the test and dataset IRIs are the same with or without it. The collection itself is still made with `Dataset` and `save_dataset`. docs/howto/publish-a-dataset-collection.md shows the route in a new section.

- **Products are named by their manufacturer and model.** `battinfo.naming.handle_for()` and `title_for()` take `manufacturer=` and `model=` for the spec types a manufacturer or supplier makes (`PRODUCT_KINDS`). The handle is `<manufacturer>/<model>-<kind>` (`samsung-sdi/inr18650-35e-cell-spec`) and the title is the manufacturer's name and the model with no kind words (`Samsung SDI INR18650-35E`); a model that repeats the maker's name is not doubled. The group is the manufacturer's organization handle when the reference carries one, so two spellings of one company land in one group. `organization_handle()` builds an organization's handle, a single bare segment that, like a collection's, carries no kind word, and the kind-word warning no longer asks organizations for one.

- **Records can carry a handle, and `battinfo.naming` builds handles and titles.** Every record type now has an optional `handle` next to its `name`: a short slug such as `flores-ocv/graphite-aq-1-063b77-cell`, unique within one registry workspace and shown as `<workspace>/<handle>`. It is display text, never identity, so it can be corrected without moving the IRI. The schemas define it once per file as `$defs/Handle` (lowercase ASCII segments joined by `/`, each made of letters and digits separated by single hyphens, at most 120 characters), so a handle off that grammar is a `schema.pattern` error. A handle that follows the grammar but does not end with its record type's kind word (`cell-spec`, `material-lot`, `test-spec`, ...) gets a `semantic.handle_kind_word_expected` warning, under every policy; collections carry no kind word and are not checked. `battinfo.naming.handle_for()` and `title_for()` build both names from structured parts (group, material kind, the source's variant label with its material prefix dropped, sample, method), `KIND_WORDS` holds one kind word per entity kind, and `is_valid_handle()` checks the grammar. `record_to_jsonld()` emits the handle as one more `schema:identifier`, a `schema:PropertyValue` with `schema:propertyID` `battinfo-handle`, so no context term was added. The record models, the `battinfo.api` builders, `ws.add(...)` (cells take `handles=[...]`) and the draft files read by `ws.load()` all accept a handle; none of them makes one up. How-to: docs/howto/name-your-records.md. The registry and the website vendor the schemas and need a re-sync.

- **`ws.add("test")` can pin a published identity.** A test's IRI was seeded from its cell, type, protocol and name, and its datasets' IRIs from the test and their own names, so retitling a test minted a new test and new datasets. `iri=` (a full `https://w3id.org/battinfo/test/...` IRI) or `uid=` now pins the test, and `dataset_iris=[...]` pins the datasets made from `data=`, one per file in order. They are checked before anything is created, and a pin already used by another test in the session is refused.

- **How-to: publish a dataset collection.** A new page, `docs/howto/publish-a-dataset-collection.md`, walks through a collection of three datasets: when a collection is worth having, how to save the collection and its members with `Dataset` and `save_dataset`, how to check the deposit graph with `preview_jsonld()` and `validate_publication_report`, and what the JSON-LD looks like. It also states the rules that keep the links stable: the collection IRI is seeded from its access URL and name, so the name is frozen once published; the collection publishes before its members; and a collection has no distributions and no `about`. Its code runs in the doc-snippets CI job.

- **`chemistry` has a proper vocabulary: 33 labels in two levels.** The
  nine recognised labels mixed three things: the couple (`li-ion`),
  rechargeability (`li-primary`) and the electrolyte (`alkaline`). That
  left no correct label for a rechargeable lithium-metal cell, and made
  `li-mno2` and `li-metal` look like alternatives when one is a kind of
  the other. A label now names the electrochemical couple only.
  Rechargeability stays in `rechargeable`, and Li-ion electrode materials
  in the electrode basis fields. A label may be narrower than another
  (`li-mno2`, `li-fes2`, `li-socl2`, `li-s` and others under `li-metal`;
  `alkaline-zn-mno2` and `zinc-carbon` under `zn-mno2`; `leclanche` and
  `zinc-chloride` under `zinc-carbon`), and each maps to its own
  domain-battery class. New families: `k-ion`, `mg-ion`, `ca-ion`,
  `zn-air`, `zn-hgo`, `ni-mh`, `ni-cd`, `ni-fe`, `ni-zn`, `lead-acid`,
  five metal-air systems and three flow systems. The full table is
  generated into the property reference page. `li-primary`, `alkaline`
  and `znmno2` keep resolving as aliases; validation flags them with a
  `semantic.controlled_value_superseded` warning that names the label
  to use. Two mappings were wrong and are corrected: `zn-mno2` resolved
  to the alkaline class, one of its three variants, and now resolves to
  `ZincBattery`; `zinc-carbon` resolved to `AlkalineCell` and now
  resolves to `ZincCarbonBattery`. The records context gains the 28 new
  class terms (append-only, 617 to 645).

- **Read side of the registry: `battinfo.registry.Registry`.** Until now
  the package could publish to a registry and search titles, but offered
  no way to get from a dataset record to its measurement data. `Registry`
  lists records of any type with full pagination, fetches a full record
  with its links and files, downloads a dataset's data file with SHA-256
  verification into a local cache, and loads it as a DataFrame.
  `Registry.catalog()` returns one row per dataset joined with its test
  kind, cell, cell spec, format, chemistry and stated capacity, which is
  the table to filter before downloading. `read()` renames columns to
  machine-readable BDF names by default, because published files spell
  them in more than one way. Listing and lookup need only the core
  install; `read()` and `catalog()` need the `tabular` extra. Marked
  provisional: method names are expected to stay, catalog columns may
  grow. How-to: docs/howto/read-registry-data.md.

- **Semantic contracts, first slice (post-review hardening roadmap).**
  Three new contract gates make the emission promises machine-checked by
  an independent consumer:
  - *Graph equivalence:* inline and URL emission modes are compared as
    RDF GRAPHS (rdflib + structural blank-node hashing) over the whole
    packaged corpus - not as JSON spelling, so a defect shared by a
    generator and its expected output can no longer certify itself. The
    sweep caught a residual mode divergence: the per-document context
    override that keeps PrismaticBattery on its current underscore-named
    class (the hyphen twin is deprecated upstream, domain-battery 0.20.2
    issue #73) was silently dropped in URL mode. URL mode now emits the
    hosted context plus a local override patch whenever a document term
    disagrees with the append-only v1 context, so both modes expand to
    the same graph and carry the current class.
  - *SPARQL domain questions:* the merged corpus graph answers consumer
    questions with independently stated expectations - every cell
    instance names a spec the corpus describes, a nominal capacity is
    retrievable by class and explicitly a ConventionalProperty with the
    record's own value, and parameter claims expose their epistemic
    basis (provenance_class) per claim.
  - *Reference-link inventory:* every schema-declared record-IRI link
    must be either resolved by strict reference validation or exempted
    with a stated reason - adding a link field to a schema now forces the
    decision (the F6 class of defect cannot recur silently). The gate
    immediately surfaced two more unvalidated links, both now validated:
    `electrode_spec.active_material_spec_id` and `channel.equipment_id`.

- **An electrolyte can have more than one salt.** `salt` takes one salt or a list of them, the same way `solvent` does, so a dual-salt electrolyte such as LiPF6 + LiFSI is expressible; a single salt stays valid. Both JSON-LD exports write every salt, and substance resolution checks each one.
- **An Empa coin cell example with its cell and half-cell protocols.** `examples/cell-spec/cell-spec-5hy0-g0f7-bxzz-tmtm.json` holds every value of the filled coin cell template (CoinCellSchema 2.0.0) of the BattINFO/CatINFO converter. The physical cell (ID, name, assembly date, operator) is `examples/cell-instance/cell-cfdv-7qzr-ne91-2y8x.json`, and the two half-cell rated-capacity measurements vs Li/Li+ are test protocols (`test-protocol-xj15-1cpp-amcv-kyxz`, `test-protocol-gc8e-hqby-ve43-efza`).
- **The Empa example links its measurements.** Each electrode's rated capacity is a measured value whose conditions (current density, voltage limits, Li/Li+) emit as the `BatteryMeasurement` it is the output of. The two half cells are their own specs and cells, each with a capacity-check test that conforms to its protocol, and the full-cell cycling test points at a dataset record that carries the template's `@References` (authors with ORCID, publisher, licence, DOI, publication, data files).
- **More units and materials map to EMMO.** `µL` now emits its EMMO unit instead of unit text, TMSPi (`TrisTrimethylsilyPhosphite`) and stainless steel resolve to their classes, and a `current_density` measurement condition emits as `ElectricCurrentDensity`.
- **An organization can carry an external IRI, and a person several affiliations.** Every `Organization` takes an optional `same_as` (ROR, Wikidata), emitted as the node's `@id`, or as `schema:sameAs` next to a BattINFO organization IRI. An inline component's manufacturer and supplier (electrode, coating, current collector, material, electrolyte, salt, separator) take a name or such an object, as the housing parts and component records already did (`modules/common/organization-ref.schema.json`). A person's `affiliation` is one organization or a list.
- **A register of publisher prefixes.** `src/battinfo/data/namespace/prefixes.json` lists each prefix, a number of four or more digits, with its holder, whether records are minted under it, where those records live and the date it was allocated. `records_rdf` and `records_page` are https URL templates for a record's RDF and its human page, built from `{uid}` and optionally `{segment}`, or null. 1000 is BattINFO and holds definitions only; 1001 is the Battery Genome registry, which serves its records itself; 1002 is Battery Data Commons. `battinfo.namespace` takes its prefix constants from the file, `PUBLISHER_PREFIXES` holds the entries and `publisher_prefix()` returns one, or `None` for a number nobody holds. A JSON Schema for the file ships beside it, and section 6.4 of IDENTIFIER_POLICY.md says how numbers are given out.
- **Each release publishes its inferred ontology, and the 2024 ontology keeps its address.** For a final tag the docs deploy writes `battinfo-inferred.ttl` beside each `battinfo.ttl` it publishes, which is where https://w3id.org/battinfo/inferred and https://w3id.org/battinfo/X.Y.Z/inferred lead: ROBOT merges the import closure, the HermiT reasoner adds what it infers, and the file declares the versionIRI `https://w3id.org/battinfo/X.Y.Z/inferred`. ROBOT reads EMMO 1.0.2 from the release's own `emmo.ttl` (`.github/workflows/docs-deploy-catalog.xml`): the squashed EMMO that w3id serves for that version makes HermiT find 3670 unsatisfiable classes, while the release's modules give a coherent closure, as in domain-battery's own release. The file is optional. When ROBOT is missing, fails or runs past 20 minutes, the ontology is published without it, the job warns, and a root `battinfo-inferred.ttl` of an older version is removed. Before a release replaces the root, the deploy keeps the 2024 `battinfo.ttl`, whose versionIRI is https://w3id.org/battinfo/0.8.0-beta/battinfo, in `battinfo/versions/0.8.0-beta/` with its inferred file, and it removes the root `versions/` folder, which held copies of that file under the numbers of older releases. `scripts/check_hosted_files.py --ontology-routes` and `--ontology` check the inferred and 0.8.0-beta IRIs as well (#485).
- **Publishers can release vocabularies under `def/`.** A release is one Turtle file, `def/{prefix}/{X.Y.Z}/vocab.ttl`, for a prefix in the register, with the ontology IRI `https://w3id.org/battinfo/def/{prefix}` and the version IRI `.../def/{prefix}/{X.Y.Z}`; `def/README.md` gives the rules. `scripts/check_def_vocabularies.py` checks each release (IRIs, version, title, licence, `owl:priorVersion`, a label and definition for each term, no term removed), and with `--unchanged-since` that no merged release has changed, which CI runs on every pull request. Each docs deploy, of `main` or of a tag, adds the new releases to GitHub Pages as `scripts/build_def_site.py` lays them out, never replaces a published one, and serves the newest final release at `def/{prefix}/`. The first is Battery Data Commons' vocabulary of dataset kinds, `def/1002` release 1.0.0. BattINFO (`def/1000`) and Battery Genome (`def/1001`) each have an empty release 0.1.0, so their addresses answer until they release terms. A release's page is now in the BattINFO style, light or dark, laid out as vocabulary documentation usually is, and also shows the vocabulary's description, publisher, issue date and links to the publisher's own documentation, outlines each concept scheme, and gives each term its scope notes, other labels, broader and narrower terms and SKOS matches, naming a matched EMMO term. Pages of releases already published are rebuilt on the next deploy; their files stay as they are. The JSON-LD workbench on battinfo.org no longer reports `def/` IRIs and shared things (`id/{uid}`) as invalid identifiers. Battery Data Commons' vocabulary has a release 1.0.1 that names its creators, the seven people the Battery Data Commons site lists, by their ORCID iDs and their organizations by ROR IDs, with the same terms as 1.0.0, and a release page lists the creators a vocabulary names, with their affiliations.
- **battinfo.org’s /create page is an authoring form for every record type (beta).** It builds the form from the vendored JSON Schemas rather than a hand-written field list, so it covers all 22 record types and cannot drift from the package: start from nothing, a curated template or a record you upload, validate in the browser, download as BattINFO JSON. A new draft carries no identifier (the library mints it on save), a record opened from a file keeps its own, and the page emits no JSON-LD. The electrode-basis fields suggest the bases the JSON-LD transform recognises (`entity_type_map.json`). Fields are added from one menu that filters as you type, and a map's entry names are picked there or typed. A `property` map offers property keys, and conditions and setpoints offer the keys the JSON-LD transform gives an EMMO class (a test protocol's conditions have their own list), which a test holds to the package's tables. What is added is brought into view and focused. A list item keeps its own open or shut state when an item before it is removed, and is headed by its `name` when it has one. Sections are boxed, each depth a shade darker, and on a narrow screen a field's name sits above its value. It replaces the playground that lived at /create and hand-listed six object types; the Python that authors a record, which the playground also showed, already lives in /docs. `npm run check:create` runs the page’s own modules over every record type, every template and all 142 records in `examples/**` in CI.
- **The deposit's publication check compares the graph with its records.** `battinfo.validate.record_fidelity_report(graph, record_sets)` warns, as `publication.record_field_not_emitted`, about each field a test, cell or dataset record fills and its node in the deposit graph does not carry, naming the record and the field. `ws.preview_jsonld()` and `ws.zenodo()` run it, and the preview prints the count next to the node count. A table in `validate/publication.py` names the graph term of every record field, or why the field is left out, and a test fails when a schema field is in neither.
- **`state_of_charge`, `initial_state_of_charge` and `applied_pressure` are test conditions with EMMO classes** (`StateOfCharge` and `Pressure`), on test protocols and on tests, and an as-run `ambient_temperature` is an `AmbientCelsiusTemperature`, the class the records context already gives the key. On a protocol they fell back to a `schema:PropertyValue` with the `publication.test_condition_unmapped` warning. `Pa` maps to EMMO `Pascal` (unit map 0.6.1), and the records context gains the terms `Pressure`, `AmbientCelsiusTemperature` and `Pascal`.
- **`ws.zenodo()` takes more of the Zenodo form.** `access_right` (with `embargo_date` for an embargo and `access_conditions` for restricted access), `version`, `related_identifiers` and `publication_date` go on the form, and a value Zenodo cannot take stops the call before anything is sent. The funding project's page is added after the given related identifiers, as before. `version` also reaches the deposit graph as `schema:version`, as it already did from `ws.preview_jsonld()`. `auto_keywords=False` sends only the given keywords, without `BattINFO`, `battery`, `electrochemistry` and the fields of each cell spec. `publisher=`, in `ws.zenodo()` and `ws.preview_jsonld()`, names the publisher of the deposit graph by name, ROR or registry organization IRI; without it the graph takes the first affiliation among the creators and contributors, as before. Left out, each keeps the form as it was.
- **A deposit can go as one zip archive, or unzipped.** `ws.zenodo()`, `ws.preview_jsonld()` and `ws.preview_rocrate()` take `bundle=`. `"by_kind"`, the default, zips a deposit of more than 90 data files one archive per test kind, as before. `"single"` zips every data file into one archive, named by `archive_name=` (`data.zip` by default), and `"none"` deposits each file as itself, with a warning before anything is sent when the deposit would hold more than the 100 files Zenodo takes in one record by default. The archives of `"by_kind"` are still named by `battinfo._deposit_files._archive_name` (#475).
- **The deposit graph names the version a new version follows**, as `dcat:previousVersion` on the catalog (DCAT 3). `ws.zenodo()` takes it from the deposit, and `ws.preview_jsonld()` takes it as `previous_version=`.
- **A deposit can carry files that document it.** `ws.zenodo()`, `ws.preview_jsonld()` and `ws.preview_rocrate()` take `extra_files=`, a list of paths or a mapping of path to deposit name, for files such as a README or a list of checksums that belong to no dataset. Each goes up as itself, never zipped. The RO-Crate lists each as a `File` with its media type, size and sha256, and the deposit graph's catalog lists each under `schema:hasPart` as a `schema:DigitalDocument`, while `dcat:dataset` keeps the datasets alone. A path that is not a file, or a name the deposit already gives a data file, an archive, `battinfo.json`, `ro-crate-metadata.json` or another extra file, stops the call before anything is sent. `.battinfo/zenodo.json` (or `zenodo-sandbox.json`) records the names. A re-run keeps an extra file that has not changed and replaces one that has, and a draft run that leaves one out removes it from the draft and warns, naming it. A publish that would leave one out of the record is refused before anything is sent unless the call passes `extra_files=[]`, so `ws.publish(zenodo=True)`, which takes no extra files, refuses a draft that holds them. `EXTENSION_MEDIA_TYPE_MAP` gives `.md` as `text/markdown` and `.txt` as `text/plain`, which a data file with either suffix now gets too.
- **The docs list every file a workspace deposit holds.** A new section of the dataset-collection how-to names the data files or their archives, `battinfo.json`, `ro-crate-metadata.json` and the extra files, and says that only `build_zenodo_package()` writes `battinfo.bundle.json` (#474).

### Changed (breaking — identifiers)

- **Every parameter set now mints under `dataset/`, with a new uid.** Claim batches and parameter files get `https://w3id.org/battinfo/dataset/{uid}` IRIs instead of `spec/` ones. Nothing is ever an instance of a parameter set: it is one piece of data from one source, produced by one calibration or extraction, so it is a dataset (IDENTIFIER_POLICY 6.1 and 6.3, ruling of 2026-10-11). The seeds changed with the namespace, so no uid minted under `spec/` comes back under `dataset/`. A claim batch's uid is `stable_uid("parameter-claims:<target>:<scope>[:<electrode_polarity>]:<name>")` (it was `parameter-set:...`) and a parameter file's is `stable_uid("parameter-file:<parameters_sha256>")` (it was `parameter-set-file:...`). The builders and a save of a record without an id mint through the same two recipes, never under `spec/`, and an explicit `id=` on a claim batch must be a `dataset/` IRI. The five packaged parameter-set examples, all BPX files, carry their new IRIs.
- **The 18 parameter sets published under `spec/` are republished, not moved.** The 17 claim batches and the Schmitt et al. 2026 file are published again as new `dataset/` records that name the old IRI in `supersedes`, and the old IRIs keep resolving as superseded pages that point at their replacements. The Schmitt file record `spec/szxp-xwnx-vhyf-rvm0` is superseded by `dataset/7jnc-cjtw-5h3a-5t52`. `supersedes` now belongs to both flavours (`create_parameter_set(supersedes=...)`, `to_parameter_set(supersedes=...)`, `dcterms:replaces` in JSON-LD) and takes a `dataset/` or a `spec/` IRI. Only the publisher of the old record can supersede it: the registry refuses a `supersedes` from anyone else.
- **Local `spec/` parameter sets still load and validate, with a warning.** The schema's `parameter_set.id` accepts a `spec/` IRI for a record minted before 2026-10-11, so such a record validates, saves and is found by its IRI, and gets the warning `semantic.parameter_set_legacy_namespace`, which names the `dataset/` IRI its replacement mints. Under the publisher policy that warning is an error, so `ws.submit()` and `ws.zenodo()` refuse the record (`ws.zenodo()` before it sends anything to Zenodo, a draft included) and say what to do instead: `supersede_parameter_set(record)` makes its replacement, a `dataset/` record minted from the current seeds that supersedes it, with everything else unchanged. `query_parameter_sets()` marks such rows with `minted_under_spec`. It and `collate_claims()` leave out a record that another record in the result names in `supersedes`, so a source whose old and new records both sit in a workspace is not counted twice; `include_superseded=True` keeps it. A parameter set that supersedes itself, keeps the uid of the record it supersedes, or carries the uid its fields had under `spec/` (the old uid moved to `dataset/`, with or without `supersedes`) is an error under every policy, and the builders refuse such a uid.
- **`dataset/` holds two kinds of record.** Dataset records and parameter sets share it, and tooling reads the record, not the namespace, to tell them apart. `save_record` and the `save_*` functions refuse to save a record over one of another kind at the same IRI. The deposit checks that a dataset node names what it is about and carries at least one file apply to nodes typed as dataset records (`dcat:Dataset` in a workspace deposit, `BatteryTestResult` in a dataset publication package), the types every dataset record's node carries, so a parameter set, a plain `schema:Dataset` node, is not held to them. A deposit's catalog lists its parameter sets as members (`dcat:dataset`, `schema:hasPart`) after its per-test datasets, so a deposit holding only parameter sets passes the publication checks, and a cell spec, cell or material spec a parameter set names but the deposit does not carry gets a "defined elsewhere" stub node, as an external cell spec does; a parameter set minted under `spec/` that another record in the workspace supersedes is left out of the deposit, with a line saying so; a parameter file's file entries name the record in `schema:isPartOf`, and the validator reads a single `schema:about` or `schema:distribution` object as a one-item list (both as in #438).
- **Whitespace and Unicode composition in an identity no longer change an IRI.** Every identity seed now puts its free-text fields (manufacturer, model, name, serial number, batch, labels such as an electrode piece, size code, a test protocol's version) through one normaliser, `battinfo.entities.seed_text`, which strips them, turns each run of whitespace, no-break and other non-space whitespace included, into one space, and composes them to Unicode NFC. `"C01 "` and `"C01"` are one cell, and a manufacturer typed with a no-break space or a decomposed `é` mints the IRI of its plain spelling. Case is kept: `Example Lab` and `example lab` are two manufacturers. A locator (a URL or a data file's path) is composed to NFC and keeps its whitespace, which is part of the location. `stable_uid` itself now composes every seed to NFC, which changes no ASCII seed, so URLs and hashes keep their IRIs. The inputs whose IRIs move are those with leading, trailing, repeated or non-space whitespace, or with decomposed characters. A scan of the published records on 13 October 2026 found none, so no published IRI moves.
- **A cell spec's chemistry enters its IRI as its vocabulary key.** The cell-spec identity seed (manufacturer, model, format, chemistry, size code) is now built in one place, `battinfo.entities.cell_spec_identity_seed`, for the workspace, the `save_*` functions, a save without an id, the datasheet library and the publication package. It seeds the chemistry as its key in the chemistry vocabulary when the value matches a key or an alias after case-folding, with the alias resolved: `Li-ion`, `li-ion` and `LI-ION` are one cell spec, and `li-primary` mints the IRI of `li-metal`. A value outside the vocabulary, such as `LFP-Graphite` or `NMC622 | Graphite`, is seeded as normalised text with its case kept, and so are the manufacturer and model. The seed reads the 36 keys and aliases of the vocabulary as they stand in 0.8.0, kept in `battinfo.entities.CHEMISTRY_SEED_KEYS`, not the vendored vocabulary, so a key added to the vocabulary later moves no IRI. A cell spec whose chemistry is not spelled as its key now mints a new IRI, and the cells, tests and datasets seeded from it move with it. A spec saved before this change keeps its IRI: when the folder a save writes to (or the library file for its manufacturer and model) holds the record its old IRI names, with the same identity, the save reuses that IRI. Four published cell specs mint differently from their fields now and need their IRI pinned (`id=` or `uid=`, or an `id` in the draft) if they are rebuilt: Kodak LR03 (`spec/q9gf-7ar5-8cbm-2g0c`), Mustang LR03 (`spec/n4zq-94yj-2tkw-8f1b`), Duracell MN2400 (`spec/avzy-5vjx-5nkj-jgsj`) and Mustang CR2025 (`spec/251p-cemz-3gvx-r8pg`).
- **A material spec lifted out of a cell spec gets the IRI `ws.add("material_spec")` gives it.** `material_spec_from_component` seeded a lifted spec from its lower-cased name alone, so Graphite from Imerys and Graphite from BTR became one spec, and neither had the IRI `create_material_spec`, `save_material_spec` and `ws.add("material_spec", ...)` give the same material. It now mints through the material-spec seed (manufacturer, product, grade and kind, the kind resolved from the name or product id), and `extract_material_specs` de-duplicates by that IRI: the two graphites lift to two specs, while Graphite and graphite from one supplier still merge. Every material spec the bridge lifts gets a new IRI; `uid_seed=` still sets one.
- **The component bridge lifts an electrode through `create_electrode_spec`.** `extract_component_specs` and `component_spec_from_holder` built a lifted electrode spec with the generic component builder, seeded from the cell and the holder's place in it. An electrode holder now goes through the electrode-spec builder, which mints from its producer, product, grade, active-material kind and processing route, the kind read from the coating's first active material when the vocabulary resolves it. A lifted electrode spec gets a new IRI, the one `ws.add("electrode_spec", ...)` gives the same fields.
- **A material or electrode spec saved without an id seeds its kind as the builders do.** `save_record` seeded an id-less material spec with its raw `kind` (`Graphite`) and an electrode spec with its lower-cased one, and left the kind out when the record had none, while the builders resolve the kind through the vocabulary and fall back to the name or product id. The save now resolves it the same way, so a filled-in template gets the IRI that `create_material_spec` or `create_electrode_spec` gives the same record, and a kind the vocabulary does not know is refused with the valid kinds listed, as the builders refuse it. Such a record whose kind was an alias, or missing, gets a new IRI.
- **The publication package seeds a cell from its serial number first, as every other path does.** `build_publication_package()`, `publish_publication_package()` and the engine's `Workspace.build_publication_package()` and `Workspace.publish()` still seeded a cell without an IRI from its name when it had one, so a cell with a serial number and a different name got another IRI there than from `ws.add("cell")`, `save_cell_instance()` or `create_cell_instance()`, and renaming it moved its IRI. They now mint through the shared cell seed, `battinfo.entities.cell_instance_identity_seed`: the serial number first, then the name, then the batch, and the dataset folder's name for a cell with none of them. Only a cell with a serial number and a different name moves, to the IRI the other paths already gave it, and the test and dataset in its package move with it. The scan of the published records on 13 October 2026 found no such cell.
- **`ws.import_()` brings a test with several data files back as one test, under its IRI.** The importer made one test for each data file of a deposit test and gave every copy the test's IRI, so the next `ws.save()` re-minted all of them and the published test IRI was lost, with each new test linking one of the datasets. It now makes one test for each test in the deposit, under the IRI it was published under, with one dataset for each of its files under the dataset's own IRI. A dataset that several tests list as an output comes back once, with the first of them as its test and the others as related tests.
- **Running the same `ws.load()` or `ws.add()` cell twice adds nothing.** Re-running a notebook cell in one session loaded a second copy of a draft, or added a second test for the same data, and the next `ws.save()` gave both copies new IRIs seeded from their content, leaving duplicates beside the records saved earlier; with a pinned IRI the second run raised. A load or add that would save as a record the session already holds now returns that record: a draft loaded again, a test added again with the same fields and data files, a `CellSpec` or `TestSpec` built again with the same fields, a search result loaded again, the cells of a `from_file=` map added again, and a deposit imported again with `ws.import_()`. `ws.add("cell")` run again returns the cells it names, the ones the workspace already holds among them, in the order given, where it returned an empty list; so a notebook that adds a test to each cell it gets back adds the same tests again, which are reused too. A record that pins an IRI a different record of the session already has raises `ValueError`, and so do two cells given one IRI; a deposit holding such a record imports nothing.
- **A nested id is content: an upsert that changes only a link now rewrites the record.** The comparison behind `content_changed` removed every key named `id` at any depth, so an upsert that changed only a nested id, such as the dataset a cell links to or the IRI of its manufacturer's organisation, reported the record as unchanged and left the old file in place. It now leaves out only the record's own `id`. The content seed that keeps apart two records whose identity fields collide reads nested ids the same way, so two such records that differ only in a nested id are each minted from their own content, rather than one of them taking an ordinal suffix.
- **An IRI a record already has is never minted again.** When a record minted in a save had the IRI of another record of the session, such as a second cell spec for one manufacturer and model or a second unnamed test of one kind on one cell, `ws.save()` re-minted every record of that group from its content, including one whose IRI was pinned (`iris=`, `iri=`, an `id` in a draft), imported with `ws.import_()`, or given by a save earlier in the session. That IRI was replaced, its file stayed on disk beside the new one, and the links other records held to it were left pointing at the old IRI. Now a record keeps the IRI it had before the save, and only the records minted in that save are minted from their content, as before. A record saved in the folder by an earlier session keeps its IRI too: when records minted in a save share an IRI under which a record is already saved, the one whose save would write that record again keeps it, so re-running a notebook in a new kernel moves nothing, whether or not the first run saved between adding the two records. (A saved record is recognised by its content, so one edited in the same save in which a colliding record joins is minted from its content; pin it.) The same holds for cell specs and tests saved before 0.8.0, under the IRI the earlier rule gave them, even when the chemistry spelling or the new test seed moved them: two that collided then and were minted from their content are each found under that IRI, and so is one saved on its own then when a record with the same earlier seed (a second spec with its manufacturer, model, format and chemistry, a second run of its kind on its cell) joins in a later session. Only the record whose save would write the saved one again takes its IRI, so the newcomer never overwrites it. Two records that both had one IRI before the save raise `ValueError`, naming the IRI and the records. A record's links to its datasets (`dataset_ids`), which each save derives, enter its content seed empty, so a content IRI never depends on an earlier save; content IRIs minted within one save do not move.
- **A test's IRI names one run: its cell, kind, protocol and data, never a generated title.** A test was seeded from its cell, its kind, its protocol's name and its own name, and `ws.add("test")` titles an unnamed test after the cell as it was referenced (`C01 cycling`). So a second run of one kind on one cell in a later session got the first run's IRI, and its `ws.save()` overwrote the first run's record (instrument, time window and dataset links) without a word; a run under a protocol referenced by IRI but not saved in the workspace was seeded with the test type in the protocol's place, so runs under two published protocols collided too; and one run referenced by serial and then by IRI got two IRIs. The seed is now the cell IRI, the kind, the protocol and the run. The protocol enters as its IRI whenever the test names one, saved in the workspace or not, as its name only when it has no IRI, and never as a name read from a copy under `.battinfo/references`. The run is the location of the test's first data file, the locator a dataset's IRI already uses; a test without data uses a start time the caller gives (`ws.add("test", started_at=...)`, new, with `ended_at=`), and one with neither uses the name the caller gives it, as a cell without a serial number is seeded from its name. A title BattINFO generates, such as `C01 cycling`, never enters, and nor does a start time read from a data file, so converting again after a `batterydf` upgrade keeps the IRI. Renaming a test with a data file or a start time keeps its IRI; renaming one with neither gives it a new IRI, so pin a published one with `iri=`. A test with no data file, no start time and no name is one run per cell, kind and protocol, and `ws.save()` refuses to let such a test replace a saved test that records another instrument or time window: it names both and says how to add the run (`name=`, `started_at=` or `data=`) or update the saved test (`iri=`), and writes no cell, test or dataset. `save_test()` and a save without an id use the same seed, with the start time, else the name, as the run (they know a cell's labels only from a `Cell` object, so a name such as `C01 cycling` given there counts as the caller's), and a save without an id now mints a test that has a cell and a kind, where it refused one with no name or protocol name. `battinfo batch package` seeds each test from its data file's location in the cell folder. Every test minted from its fields gets a new IRI, on every path (the workspace, the engine, `save_test()`, a save without an id, the publication package and the batch path), and so does every dataset seeded from such a test, because a dataset's seed includes its test's IRI. A test already saved keeps its IRI: when the folder a save writes to holds a test under the IRI the earlier seed gives, with the same cell, kind, protocol and data files (or the same start time, for a test without data), the save reuses that IRI and the test's datasets keep theirs. To keep the IRI of a test published earlier and rebuilt in a new folder, pin it with `iri=` or `uid=`, and its datasets with `dataset_iris=[...]`.
- **A cell label binds only the cell it names.** `ws.add("test", cell=...)` and `ws.search(type="cell")` matched a label by the six characters it ends in as well as exactly, so `LAB-2025-000001` bound the cell `LAB-2024-000001`, in the session or in the registry, and `NMC-sample` bound the registry's `LFP-sample`, without a word. A serial number or name now has to match a cell's exactly. A short ID counts only when the label is one on its own (six characters of the UID alphabet, such as `063b77`), and then finds the cell whose IRI, serial or name carries it; an exact match wins over it. `ws.add("test", datasets="glob")` matches a file named after a cell's serial or name before it reads a short ID in the file's name, with the file's extension and the data-format suffixes before it (`.bdf`, `.csv`, `.parquet` and the like) taken off one at a time, so `LAB-2024-000001.bdf.csv`, the name `ws.convert()` writes, names `LAB-2024-000001` and never `LAB-2025-000001`. A dot that is part of a serial stays: `S1.6.csv` names `S1.6`, never `S1`. A file named by a short ID alone (`gm6pmr.bdf.csv`) finds the cell whose IRI, serial or name carries it, but a short ID at the end of a longer name (`cycling-gm6pmr.csv`) finds only the cell whose IRI it is the short ID of. `ws.add("cell")` no longer skips a new serial as already in the workspace because a held cell's serial ends in it, and reading the saved cells back no longer makes a cell the session holds ambiguous under its own serial, whether or not that cell has been saved yet. `ws.search(type="cell")` applies `serial=` and `batch=` together, where `batch=` used to replace the serial.
- **A label that several cells answer to is refused, and a cell bound from the registry is named.** When the workspace held no cell for `ws.add("test", cell=...)`, the registry fallback took the newest registry cell with that serial or name, whoever had published it. Now several matches raise `ValueError` listing each cell's IRI, label, spec and publisher, with how to pass the one you mean by its IRI, and a single match prints a line naming the cell and its publisher. A label that several cells of the session answer to raises with every candidate listed too. `ws.search(type="cell")` hits carry `publisher_id` and print it.
- **`ws.submit()` reports an IRI another publisher holds instead of retrying it as a new version.** Every 409 from the registry was retried once with a bumped `source_version`. A 409 with `conflict: "canonical_identity"` means the record's IRI is registered to another publisher, which a new version cannot change, so it is no longer retried: its outcome has status `conflict`, with `existing_iri` and `publisher_id`, and the message says how to give the record an identity of its own (a serial or name only your lab uses, `serial_numbers=` or `names=`, or a pinned IRI, `iris=`, `iri=` or `uid=`), or, for a spec or parameter set, to reference the published record with `ws.load(ws.search(...))`. Lab labels such as `S1` stay unscoped until 0.9, as the known limitations say, so the getting-started page, `ws.quickstart()`, guide 6 and the workspace pages no longer register their example cells as `S1`, a label every reader would mint and submit as one IRI; they use `MYLAB-P45B-001` and `MYLAB-50E-001`, with a note to use the serial printed on the cell.
- **`battinfo batch init` and `battinfo batch add` mint a cell as every other path does.** The batch path seeded a cell from its spec, its batch (or the word `batch`) and its serial number, through a seed of its own, and a cell without a serial number from its place in the batch, so the first cells of two batches of one spec without batch ids shared an IRI. A cell with a serial number now gets the IRI that `ws.add("cell")`, `save_cell_instance()` and `create_cell_instance()` give it, from the shared cell seed (spec, serial number, batch). A cell without one gets a random IRI, recorded in its `battinfo.yaml`, where `battinfo batch package` reads it, so keep that file. `battinfo batch init --force` keeps the IRI each cell folder of the batch already records for the same cell spec, a batch made before this change included, so running it again moves nothing. Every cell this path mints from a serial number gets a new IRI, and the tests and datasets `battinfo batch package` makes for it move with it. Pin an IRI you published with `--iris` (`cell_iris=`). The scan of the published records on 13 October 2026 matched no published cell to a batch-path IRI.
- **IDENTIFIER_POLICY section 5 describes minting as the code does it.** It described central, random minting by the registry, with reservation and an issuance log. It now says that BattINFO mints a uid on the machine that writes the record, through `entities.stable_uid` and the seed builders in `battinfo.entities`, and that the registry takes the IRI a submission carries, mints one with its fallback minter only for a submission that carries none, and refuses another publisher's submission of an IRI already registered. It names the paths outside the identity contract until 0.9: the component and equipment builders (`create_component_spec`, `create_component_instance` and their per-family wrappers, `create_equipment_spec`, `create_equipment`), which give a record without `uid=` or `id=` a random IRI; a batch-path cell without a serial number; and the BattInfoConverter, solid-state database, Discovery and Battery Data Commons importers, which mint from their own seeds. It also names the paths that see less of a record and so mint another IRI for it: `save_test()` and a save without an id for a test with data files, a save without an id for a dataset of a test, the publication and batch packages for datasets and for some tests, and `battinfo batch init --batch-id` beside `ws.add("cell")`. Section 5.2 says which seeds take a name (a cell without a serial number, a test protocol, a dataset's title, a test's caller-given name when it has no data or start time), section 13 now puts the audit log on what the registry accepts rather than on an issuing authority BattINFO does not have, and section 16 no longer counts a hashed uid's 80 bits as entropy. Section 5.5 says how seeds change from now on: a seed change after 0.8.0 keeps the IRIs minted under the old seed findable through a legacy-seed lookup, and a 0.8.x patch keeps every IRI already on disk or published. The known limitations list the exempt paths, and `docs/identifiers.md`, `docs/guarantees.md`, `docs/data-federation.md` and battinfo.org's federation page no longer say that the registry mints every IRI or that every path uses the same seeds.
- **The "Build a cell from components" how-to can be run twice.** It built its electrodes with the generic component builder and its electrolyte, separator and housing without a uid, so each run gave every part a new random IRI, saved a second copy of each, and pointed the cell spec at the copies. It now builds the electrodes with `create_electrode_spec` and `save_electrode_spec`, which mint from the electrode's identity, derives the uids of the other three parts from their natural keys, and ends with a sweep under the strict policy; a test runs the page twice in one folder. The docstrings of `template_component_spec` and `template_component_instance`, which said a component without an id never gets a random IRI, now say that `create_component_spec` and `create_component_instance` give one.
- **What moves in 0.8.0, and how to keep an IRI you published.** A record saved from its fields mints a new IRI in 0.8.0 when free text in its identity has leading, trailing, repeated or non-space whitespace or decomposed characters; when it is a cell spec whose chemistry is not spelled as its vocabulary key, such as `Li-ion`, `LI-ION` or the alias `li-primary`; when it is a material or electrode spec lifted out of a cell spec, or one saved without an id whose kind was an alias or missing; when it is a cell with a serial number and a different name in the publication package; when it is a test, on every path, or a dataset seeded from one; and when it is a cell `battinfo batch init` or `battinfo batch add` mints. Records seeded from a moved record (the cells of a cell spec, the tests of a cell, the datasets of a test) move with it. A cell spec or test already saved in the folder a save writes to keeps its IRI, because the save finds it under the old seed. Anywhere else, pin the IRI you published: `iris=[...]` on `ws.add("cell")`, `iri=` or `uid=` and `dataset_iris=[...]` on `ws.add("test")`, `id=` or `uid=` on the `create_*` builders, an `id` in a draft for `ws.load()` or a `save_*` function, `id=` on `CellSpec`, `Cell`, `Test` and `Dataset` for the publication package, and `--iris` on `battinfo batch init`. `tests/test_golden_iris.py` lists every IRI that moved, with the reason.

### Changed

- **A quantity's `value` holds a number only; text goes in `value_text`.** The shared quantity schema (`modules/common/quantity.schema.json`), which 19 of the 22 record kinds use, and the Quantity of `battinfo.base.schema.json` accepted any string as `value`. A value such as `"2.5"` or `"25 XX"` passed strict validation on a material spec, a test condition, a parameter-set claim or an entry in a cell-spec property's `conditions` map, and was published as a string where RDF readers expect a number. These schemas now take a number in `value`, as the cell-spec property already did, and the validation message for a string there says where text goes. Records that store text in `value` must move it to `value_text`. Reading an older record does this for you: `ws.import_()`, `ws.load()` (every quantity of a cell-spec or equipment-spec draft, those of the electrodes, electrolyte, separator, housing and construction included, and the properties of a cell spec found with `ws.search()`), `ws.add("equipment", spec=...)` (the spec it is given, as a record, a path or an IRI) and an upsert through `save_record` turn a numeric string such as `"2.5"` into the number and move other text to `value_text`, ahead of any text already there (`"3.6-3.7; at 25 C"`), with a warning that names each value moved. An upsert also rewrites a saved copy that held text, even when its content is otherwise unchanged, and warns as it does. The Create page on battinfo.org, whose validator checks against the same schemas, now writes input that is not a number to `value_text`, and to `hasStringValue` in its JSON-LD, and offers `count` as the unit of a cycle life. When the published corpus was scanned on 13 October 2026 (registry corpus revision 1892: all 1,695 records in battinfo-records and a sample of 295 registry records), none had text in `value`. The schemas served under `https://w3id.org/battinfo/schema/` change in place for this, and [the erratum to section 11.1 of IDENTIFIER_POLICY.md](IDENTIFIER_POLICY.md#erratum-changes-made-in-place-before-080) lists it among the changes made before 0.8.0.

- **Units are read with their case, and a unit with no EMMO unit IRI draws a warning.** Validation lower-cased every unit before comparing it with the units a property accepts, so a nominal voltage of 3300 `MV` passed strict validation as millivolts while the JSON-LD export found no unit for it. A case variant that swaps the prefixes milli and mega (`MV` for `mV`, and likewise `MW`, `MWh`, `MA`, `MΩ`, `MAh`, `Mg` and `MM`) is now `semantic.unit_mismatch`, an error under strict, and the message asks whether the milli unit was meant. Other case variants, such as `ah`, `v`, `kwh` and `KG`, still pass, with the new warning `semantic.unit_unmapped`, which names the symbol to write. The same warning, never an error, marks any unit the export can only keep as text (`schema:unitText`) because it has no EMMO unit IRI, in a record's `properties` and in the `property` maps of material, material-spec, electrode and electrode-spec records, such as `year` on a calendar life or `%/month` on a self-discharge rate, for which the pinned EMMO closure has no unit, and `cycles` and `days`, for which it suggests `count` and `day`. No packaged example draws it. `battinfo properties list` and `battinfo properties show` list the unit map's symbols (`Ah`, `mΩ`, `°C`, `Wh/kg`) instead of lower-cased tokens, and their example unit, like the one in the hints of validation errors, is a symbol with a unit IRI where one exists. Unit, range and plausibility issues on these maps give the path of the property (`properties.nominal_voltage`, `material_spec.property.specific_capacity`) instead of `specs.<name>`.

- **Opening a workspace no longer exports `.battinfo/credentials` to the environment.** `battinfo.workspace()` copied the `BATTINFO_*`, `R2_*` and `ZENODO_*` values of the folder's credentials file into `os.environ`, so code could read them back with `os.environ.get(...)`. The file is now read into the workspace object, and the workspace looks up every credential in one order: an argument passed to the call, a value `ws.login()` set in this session, an environment variable, the workspace's own `.battinfo/credentials`, then the default. To check a credential, call `ws.has_credential("ZENODO_API_TOKEN")`, or `ws.credentials_status()` for every name with its source (`login`, `environment`, `credentials_file` or `default`, never the value); `ws.whoami()` also says where each credential it used came from. The file `ws.setup()` writes lists the order, and guides 3 and 6 use the new check. A name set on more than one line of the file now takes the last value, and `ws.login()` leaves one line for each name it saves. Code outside the workspace that reads the environment, such as `battinfo.registry.Registry()`, `battinfo.publish(..., destination="registry")` and `battinfo.zenodo.upload_zenodo_package()`, no longer sees a workspace's file once the workspace is open: export the values or pass them as arguments.

- **The v1 records context defines the classes the fixed emitters write.** `Charging`, `Discharging`, `ElectricResistance`, `CurrentControlledProcess`, `PowerControlledProcess`, `LowerCurrentLimit`, `UpperCurrentLimit`, `ConstantVoltageCharging`, `ConstantVoltageDischarging`, `Mesh` and `Foam` are added as the bundled EMMO context defines them, so the test-method and current-collector fixes need no second deployment of the hosted context. `RatedEnergy`, `StoredEnergy`, `MetalOxideElectrode` and `PercentUnit` arrive through the curated maps, and `LithiumTitanate` and `LithiumManganeseOxide`, the classes of the `lto` and `lmo` material kinds, from `material_kinds.json`: a parameter set whose target is one of those kinds is typed with them. With the twelve unit names that unit map 0.5.3 and 0.5.4 add (under Fixed), v1 grows from 676 to 705 terms; apart from the corrections under Fixed, no term changes.

- **A negative electrode that contradicts the chemistry is an error under the strict and publisher policies.** The new rule `semantic.chemistry_electrode_conflict` judges what a cell spec states, not the classes it emits, since the chemistry now decides those. It reports a full `li-ion` cell with a lithium-metal negative, a `li-metal` cell (or one under that label, such as `li-s`) with any other negative, a zinc couple with any negative electrode other than zinc, and a zinc negative under a chemistry that is not a zinc couple. Lithium as the counter or reference electrode of a half cell or a three-electrode cell is no contradiction, and a chemistry or basis outside the vocabulary is not judged. `ws.save()` validates under strict, so such a record no longer saves; the default and ingest policies report a warning.

- **A current cutoff types as `LowerCurrentLimit` or `UpperCurrentLimit`.** It was the generic `TerminationQuantity`. A current cutoff in a unit of another quantity (`V`, `C`, `Ah`) keeps the generic class, since a current limit is an electric current, and so do C-rate and capacity cutoffs.

- **EMMO pins: domain-battery 0.20.2 → 0.21.0, domain-electrochemistry 0.37.2 → 0.39.0** (chemical-substance 0.15.0, EMMO 1.0.2 and CHAMEO 1.0.2 unchanged). The bundled domain-battery context is refreshed to the 0.21.0 release, which adds 224 terms and changes none. Every EMMO IRI in the curated maps, the class tables, both records contexts, the generated labels file and the JSON-LD of the packaged examples was checked against the new closure for existence and deprecation. Two failed: `emmo:Percent`, which the records contexts bound to `%` and EMMO declares in a units module the closure does not import, and `LithiumNickelManganeseOxideElectrode`, which upstream deprecated before 0.37.2 and which typed `positive_electrode_basis: lnmo`. This release replaces both (see Fixed).

  domain-electrochemistry 0.39.0 makes `OpenCircuitVoltage` strictly the cell-level quantity, the voltage between a cell's terminals at zero current, and adds `OpenCircuitPotential` for one electrode against a reference. A scalar `ocp` claim, the half-cell potential of an electrode material, now types as `OpenCircuitPotential`. Nothing BattINFO emits holds a cell-level open-circuit voltage, so `OpenCircuitVoltage` is no longer emitted; OCP curves and expressions stay `schema:PropertyValue` nodes without an EMMO class. `entropic_coefficient` moves to `TemperatureCoefficientOfTheOpenCircuitPotential`, the electrode-level dU/dT. Its entry used to pair the cell-level label `TemperatureCoefficientOfTheOpenCircuitVoltage` with the IRI of `CoatingThickness`, so entropic coefficients were published as coating thicknesses.

  Three more parameter keys type as classes 0.39.0 adds: `solid_diffusivity` as `GuestDiffusivity` (it was the generic `Diffusivity`), `electrode_pair_count` as `NumberOfElectrodePairs` (a subclass of the `NumberOfEntities` it used before), and `transport_efficiency`, which had no class and was typed by its value basis alone, as `TransportEfficiency`; it no longer warns `semantic.property_unmapped`. The v1 records context gains these five class terms (672 to 677) and changes none. `to_bpx` output is unchanged, since only the JSON-LD typing moves.

  The version bump changes no unit IRI (the Celsius fix under Fixed is separate). From domain-electrochemistry 0.38.0 on, the closure imports EMMO's SI-accepted units, so `AmpereHour`, `MilliAmpereHour`, `Watthour`, `KiloWatthour`, `MilliLitre`, `MolePerLitre`, `WattHourPerKilogram` and `WattHourPerLitre`, which the unit map already used, are now declared inside the pinned closure. `.tools/quality/emmo_closure_terms.py` writes the closure's deprecated terms and measurement-unit classes to a test fixture, and the mapping governance tests fail when an emitted IRI is deprecated, when a unit IRI BattINFO writes is not a unit, or when a curated class label names a different IRI from the one it is mapped to.

- **`ws.zenodo()` checks a draft as it checks a publish.** The deposit graph was checked only with `publish=True`, so a draft was created and filled whatever the check would have said, one click on Zenodo away from a DOI. The graph is now checked before the deposit exists for a draft too, with placeholders for the record id and DOI, as `publish=True` already did. A draft whose graph has errors, or whose data files are missing, is refused before anything is sent to Zenodo, and the refusal starts `Refusing to deposit` rather than `Refusing to publish`. A publish refused at that point no longer suggests leaving the deposit as a draft, since a draft is refused for the same errors. `ws.preview_jsonld()` shows the same errors beforehand.

- **Validation reports a time that cannot be a Unix time in seconds.** A `*_at` number outside the years 1 to 9999 as seconds, such as a time in milliseconds, is reported as `semantic.timestamp_out_of_range`: an error under the strict and publisher policies, so `ws.save()` and `ws.submit()` refuse the record, and a warning under the default and ingest policies. It used to get only the `semantic.timestamp_implausible` warning that any time outside 2000 to 2100 gets, which every policy lets through, and a Zenodo deposit then lost the record that held it (see Fixed).

- **`ws.submit()` records the DOI of the workspace's Zenodo deposit only once it is published, and only on the records it holds.** It recorded the DOI stored in `.battinfo/zenodo.json` as `provenance.citation_doi` on every record it sent, whether the deposit was a draft (whose DOI is only reserved), a sandbox record, or a deposit that did not hold the record. It now takes the stored DOI only from a deposit published on zenodo.org, and puts it only on the records the deposit holds, which `.battinfo/zenodo.json` now lists. A recorded draft is first checked with Zenodo, when `ZENODO_API_TOKEN` is set, so a draft published on the website counts. Otherwise the DOI is left out and a note says why. `ws.publish(zenodo=True)` leaves the DOI to this rule instead of passing it for every record. `doi=` still puts a DOI on every record.

- **One list of reserved segments, kept as data.** `src/battinfo/data/namespace/reserved-segments.json` names the 19 segments that are never record segments, each with the reason it is held, and `entities.RESERVED_NAMESPACE_SEGMENTS` and `battinfo.namespace` read it. `def`, `schema`, `shapes`, `profile`, `ns` and `versions` are new to the list. `record_iri` now refuses every reserved segment, not only `id` and `def`, and `parse_record_iri` reads none of them as a record. Sections 6.1 and 14 of IDENTIFIER_POLICY.md list the same 19, and a test keeps them equal to the file.
- **Record IRIs validate in both shapes.** The JSON Schemas and every IRI check in the SDK accept `https://w3id.org/battinfo/id/{prefix}/{segment}/{uid}`, with a publisher prefix of four or more digits, as well as `https://w3id.org/battinfo/{segment}/{uid}` (#476, #478), so a record whose parent another hub published validates. No IRI moves. The schema patterns are built by `battinfo.namespace`; `scripts/sync_schema_iri_patterns.py` writes them and its `--check` fails on drift. The served schemas widen in place, so [the erratum to section 11.1 of IDENTIFIER_POLICY.md](IDENTIFIER_POLICY.md#erratum-changes-made-in-place-before-080) lists it.
- **A maker, product model or material can be referenced as a shared thing.** A manufacturer's, supplier's, brand's or parent organization's `id`, a cell's or parameter set's `cell_spec_id`, and `material_spec_id`, `active_material_spec_id` and `base_material_id` also take `https://w3id.org/battinfo/id/{uid}`, an address only the registry mints. A record's own `id` never does. Reference checks skip such an IRI, as it never has a local record.
- **The records vocabulary has an ontology IRI of its own.** `assets/vocab/battinfo-records.ttl` declares `https://w3id.org/battinfo/vocab/records` instead of `https://w3id.org/battinfo/`, which is the BattINFO ontology's address (#481). Its 57 terms keep their IRIs. The 39 terms earlier copies dropped are declared again as `owl:deprecated`, nine with `dcterms:isReplacedBy` naming the EMMO term that replaced them, so records that use them still dereference. Both changes are in [the erratum to section 11.1 of IDENTIFIER_POLICY.md](IDENTIFIER_POLICY.md#erratum-changes-made-in-place-before-080).
- **New records mint under `https://w3id.org/battinfo/id/1001/`, with the uid they got before (#482).** A workspace, batch folder or contribution folder records its base in `record_base` when it is created; one that records none, every one made before this release, keeps minting `https://w3id.org/battinfo/{segment}/{uid}`. The `save_*`, `create_*` and `save_record` functions, the publication package, the importers and `battinfo import-protocol` take `base=` (`--base`), and a record already saved where they write keeps its IRI. No IRI that exists moves, but a `uid=` pin now mints under the base too, so pin a published record by its IRI (`id=`, `iri=`). To mint the old form in a new workspace, pass `base="https://w3id.org/battinfo/"` to `battinfo.workspace()`.
- **A record that exists keeps its IRI when a new workspace publishes it (#483).** Before `ws.submit()`, `ws.zenodo()`, `ws.publish()`, `submit_publication_package()` and `publish_to_zenodo()` send anything, each IRI minted under `/id/1001/` is looked up in the registry (`GET /resources/{segment}/{uid}`). One the registry holds in the old form is adopted: every record that names it is rewritten and saved, no uid changes, and the call lists what it adopted (`ZenodoResult.adopted`, an `adopted` key in the other results). A registry that cannot be reached stops the call and names the IRIs not checked; `allow_unchecked_iris=True` goes on without the check. A save into a folder that holds a record in the old form adopts it there instead of refusing, and a workspace refers to a record it holds, or that the registry returns, by the IRI that copy has, in either form.
- **A record the registry has retired is not adopted.** When the registry holds the record an `/id/1001/` IRI names, in either form, as `superseded` or `withdrawn`, the call stops with `RetiredIrisError` (from `battinfo._adoption` and `battinfo.ws`; `ws.submit()` raises it as a `SubmitError`) before anything is rewritten or sent. The error names the retired IRI and what replaced it; `allow_unchecked_iris=True` does not lift it. An answer without a status, from an older registry, counts as published.
- **IDENTIFIER_POLICY.md is version 1.1 (#484).** It writes the IRI ruling of 22 October 2026 into the policy: the branches of `https://w3id.org/battinfo/` and every case an address can fall into (sections 1 and 7.1), both record forms (3), publisher prefixes and their holders (6.4), shared things (6.5), prefix holders' vocabularies under `def/` (6.6, with section 14 now covering them) and version addresses (11). The 5.6 amendment is written into 5.1 to 5.6, the second section 16 is now 17, and the policy says that the BattINFO ontology's IRI is `https://w3id.org/battinfo#`.
- **`dcterms:isVersionOf` names the concept record.** In the graph `ws.zenodo()` writes, it named the published record a new version was made from, and the concept record only when an open draft was updated. It now names the concept record in both cases, and on a new record's first version too, while the version before goes in `dcat:previousVersion`. `ws.preview_jsonld(is_version_of=...)` keeps its meaning: pass the concept record there, and the previous version as `previous_version=`.
- **The Zenodo form gets a description of several paragraphs as HTML, and each keyword once.** Zenodo shows the description as HTML, where the blank line between two paragraphs of plain text collapsed, so such a description now goes to the form as one `<p>` per paragraph; one paragraph, and text that holds HTML, go as they are, and the deposit graph keeps the text. A keyword that differs from an earlier one only in case, spaces, hyphens, underscores or slashes (`LFP` and `lfp`, `li-ion` and `Li ion`) is left out of the form.
- **The warning about Zenodo's 100-file limit counts every file of the deposit, whatever the packing.** It came only with `bundle="none"` and counted the data files, `battinfo.json` and `ro-crate-metadata.json`. It now counts the extra files too, names them apart from the data files, and comes with any packing, since extra files can take a `bundle="by_kind"` or `bundle="single"` deposit over the limit.
- **A test protocol's conditions are typed as a test's are, and name their key.** In the JSON-LD of a test protocol, a temperature condition or a step's temperature was a `ConventionalProperty` with an `rdfs:label`. It now takes the class a test condition of the same key takes: `CelsiusTemperature` for `temperature`, and `AmbientCelsiusTemperature` for `ambient_temperature` and `room_temperature`. Each condition node carries its key as `skos:prefLabel`, as a test's do, so conditions that share a class (`state_of_charge` and `initial_state_of_charge`, `charging_current` and `discharging_current`) can be told apart. A temperature given in kelvin is a `ThermodynamicTemperature` on a protocol, a method step, a test and a measured quantity's conditions; on a test it was a `CelsiusTemperature`.
- **The README and the known limitations say how measured values and test-protocol values are typed.** A value stated as measured takes `MeasuredProperty` in place of `ConventionalProperty`, and a test protocol's conditions and voltage limits carry their quantity class alone. The QUICKSTART and the workspace page now list materials and electrodes among the records a workspace authors. The known limitations gain the 90-file limit of `ws.publish(zenodo=True)` and the deposit file the registry's check reads, and lose the line about records served with camelCase keys, which were published again in October.
- **A final release tag has to be on `main`.** The release workflow stops before any upload when a `vX.Y.Z` tag names a commit that `main` does not contain, since the schema and context freeze checks look for the release tags in `main`'s history. RELEASING.md adds the release-build check to run on `main` before the 0.8.0 tag, which CI runs only for the release branch and the tags, and the erratum of IDENTIFIER_POLICY.md lists that a component's `manufacturer` and `supplier` no longer take an empty string.
- **An organization of a dataset, cell, test or test protocol can carry its organization IRI.** In those four schemas an `Organization` takes `id`, an organization record in either IRI form or a maker as a shared thing, as the 17 other schemas that define one already did, so a dataset's `publisher`, `creators` and `funders` and a person's `affiliation` can name their organization record. `battinfo.Dataset` keeps a valid `id`, which it used to drop, and refuses any other with a `ValueError` that names the accepted forms, and a record's JSON-LD writes it as the organization's `@id`, with a dataset's `funders`, which it left out, as `schema:funder`. The served schemas widen in place, so [the erratum to section 11.1 of IDENTIFIER_POLICY.md](IDENTIFIER_POLICY.md#erratum-changes-made-in-place-before-080) lists it.
- **NOTICE names OEDB and PubChem.** The substance vocabulary in the package, `battinfo/data/vocab/substances.json`, takes 32 of its solvents and anions from OEDB (CC BY 4.0) and its compound identifiers and properties from PubChem, and NOTICE now lists both with their terms.
- **IDENTIFIER_POLICY.md says that a seed never reads the prefix of the record it names.** Section 5.2 now states that a record's uid stays the same whatever form or prefix its parent is named in, and that records of two prefix holders stay apart by their own prefixes.

### Fixed

- **A curated cell-spec submission no longer sends the record's local path.** `battinfo editorial publish-curated-cell-spec` put the absolute path of the record file in `workspace.editorial.record_path`; it now sends the record's folder and file name, and a package built by an earlier version has the path cut the same way before it is sent.

- **Property keys type as the curated property map says.** The emitter read `property_map.candidates.json`, which is generated review input, before the curated map, and the candidate entry won wherever both held a key: `charging_time` was typed as the `Charging` process and `min_capacity` as `Capacity`, two terms the records context does not define, so both expanded against the document base. The emitter now reads the curated map, then the hand-kept table for keys the curated map lacks, and never the candidates. The two keys only the candidate map held, `nominal_continuous_charging_current` and `nominal_continuous_discharging_current`, are curated as `ChargingCurrent` and `DischargingCurrent`, so they keep their class and no longer warn `semantic.property_unmapped`; their LinkML `slot_uri`s move off the maximum-current classes with them.

- **The v1 records context is corrected term by term before the first release.** An audit of every record-body term against the pinned closure found fifteen to correct. Each is corrected in place under the pre-release ruling (`PRE_RELEASE_CORRECTIONS` in `scripts/gen_context.py`, now 25 entries), and `records.context.json`, the LinkML `slot_uri`s and the curated maps follow, so they agree with v1. Records already published keep the old IRIs until the registry re-renders them.

  `rated_energy` and `certified_usable_energy` expand to `RatedEnergy` and `typical_energy` to `StoredEnergy`, where all three were `NominalEnergy`; the closure has no `TypicalEnergy` class, and `StoredEnergy` is the parent of both. The emitted classes change with them. `nominal_continuous_charging_current` and `nominal_continuous_discharging_current` expand to `ChargingCurrent` and `DischargingCurrent` instead of the maximum continuous currents, since a standard charge current is not a maximum.

  `hasTestObject`, `hasTestEquipment` and `cell_id` expand to the domain-electrochemistry relations the pinned context names, instead of domain-battery duplicates that carry no definition. The `BatteryTest` shape of the publish gate and the axiom in `interop-mappings.ttl` move with them, so the RDF of every published test changes. `active_material_spec_id`, a link to a material spec, expands to the relation `hasActiveMaterial` instead of the `ActiveMaterial` class.

  `%` expands to `PercentUnit`, the only percent unit in the closure, instead of `emmo:Percent`, which the pinned chain does not import; the unit map and the flat context follow (see the percent entry below). `WattPerLitre` and the `W/L` unit expand to `emmo:WattPerLitre` instead of the QUDT IRI `W-PER-L`, which does not dereference. `hasNumberValue` and `hasNumericalValue` are typed `xsd:double`, so 76 and 76.0 give the same literal under every processor; untyped, pyld 3 made 76.0 an `xsd:integer` while pyld 2 and rdflib made it an `xsd:double`.

  `ambient_temperature` expands to `AmbientCelsiusTemperature` instead of the `battinfo:ambientTemperature` placeholder, which leaves `battinfo-records.ttl`; an ambient temperature given in kelvin now warns `semantic.ambient_temperature_kelvin`. `id` expands to `schema:identifier` instead of `schema:productID`, so a record body no longer claims to be a product ID.

- **An LNMO electrode is typed with a class that is not deprecated.** `positive_electrode_basis: lnmo` typed its electrode as `LithiumNickelManganeseOxideElectrode`, which domain-electrochemistry deprecated with no replacement. It now types as `MetalOxideElectrode`, one of that class's own superclasses, so BattINFO emits no deprecated class. The v1 context keeps the old term for documents that already use it.

- **The declared chemistry decides a cell's battery classes.** Each electrode basis added its battery class whatever the chemistry, so the packaged alkaline example, an MnO2 positive on a zinc negative, was published as a `LithiumManganeseDioxideBattery`, a zinc-carbon cell picked up the same class, a K-ion cell with a graphite negative became a `LithiumIonGraphiteBattery`, and a li-ion half cell with a lithium counter electrode a `LithiumMetalBattery`. A basis now adds its class only where the class fits the declared chemistry: graphite, LTO and the lithium-ion positives to a `li-ion` cell, a lithium negative to `li-metal` and the couples under it, and MnO2 to `li-mno2` and `li-metal`. A chemistry outside the vocabulary declares no class, so its electrode bases add none either, except that a full cell with an MnO2 positive and a lithium negative is still a `LithiumManganeseDioxideBattery`. A published cell spec whose chemistry is free text, such as `LFP`, therefore loses the classes its electrode bases added when it is rendered again; set the chemistry to its vocabulary key (`li-ion`) to keep them. `entity_type_map.json` 0.7.0 records the rule as `battery_types_chemistry` on each basis entry. The alkaline example's chemistry, the free text `Zn-MnO2 alkaline`, is now `alkaline-zn-mno2`, so it types as `AlkalineZincManganeseDioxideBattery`.

- **`ws.import_()` reads back the chemistry a deposit was written with, and its electrode bases.** The importer took the last chemistry class in the described battery's stack, so an alkaline cell, whose stack ended in the class its MnO2 positive added, came back as `li-mno2` under the same spec IRI, and a `li-mno2` cell, a `li-s` cell or a li-ion half cell came back as `li-metal`. It now takes the first class the chemistry vocabulary names, which is the declared chemistry's, and rebuilds three fields it used to drop: `positive_electrode_basis` and `negative_electrode_basis` from the classes of the electrode nodes (an unrecognised basis from the label of its generic electrode, NCA from its battery class), and `cell_configuration` from `BatteryHalfCell` or `ThreeElectrodeCellDevice`. A specific NMC grade comes back as `nmc`, since every grade shares one electrode class. Deposits already on Zenodo import the same way and save with the corrected classes. When the chemistry read back contradicts the rebuilt negative electrode, as it does for a deposit whose chemistry was free text, the import prints a warning and the strict save refuses the record until the chemistry is set.

- **Test-protocol steps are typed with classes the contexts define.** The step vocabulary named `ConstantResistanceCharging`, `ConstantResistanceDischarging` and `ConstantCurrentConstantVoltageDischarging`, and the resistance setpoint `ElectricalResistance`, none of which the v1 records context or the pinned EMMO context defines. A cc, cp, cr, cccv or scan step whose direction the vocabulary did not list fell back to `ElectrochemicalProcess`, which no context defines either. All of them expanded to relative IRIs, in `record_to_jsonld` and in the deposit graph alike. A step now takes its class from one table (`data/vocab/test-method/step-modes.json`): a cc or cp step with no charge or discharge direction is a `CurrentControlledProcess` or `PowerControlledProcess`, a cv charge or discharge a `ConstantVoltageCharging` or `ConstantVoltageDischarging`, a scan step with no direction a `LinearScanVoltammetry`, and a constant-resistance or CC-CV discharge, which EMMO has no class for, the parent `Discharging`. A constant-resistance charge, and a cr or cccv step with no direction, get no class: the step keeps its parameters and its mode as `skos:prefLabel`, and the emitter and validation warn `semantic.method_step_unmapped`. The resistance setpoint is an `ElectricResistance`. The missing classes are queued upstream.

- **Current collectors are typed from their material and form fields, and a stainless steel collector no longer stops the export.** The emitter read only the collector's name, a word at a time, and the first material word won. 'Stainless steel mesh' became `Steel`, which no context defines, so `record_to_jsonld` raised on an electrode spec that passed strict validation; 'Carbon coated aluminium foil' became `Carbon`, its coating; and a collector given as `{"material": "Al", "form": "foil"}` with no name emitted nothing. One normaliser now reads the `material` and `form` fields first and the name after them. `Al`, `Cu`, `Ni`, `Ti`, stainless steel and its grades (`SUS316L`) type as their substrate, so 'Al foil' and 'Cu foil' gain `Aluminium` and `Copper`; a coated foil types as its substrate and keeps the coating as text, in a `hasCoating` node with `schema:material`, though a form word before 'coated' ('Al foil coated') names no coating; and plain steel gets no class. A mesh is a `Mesh` and a foam a `Foam`: a plain 'mesh' was a `WovenMesh`, which now needs the word 'woven' in the name, and 'expanded' or 'electrospun' make an `ExpandedMesh` or an `ElectrospunMesh` the same way ('Woven stainless steel mesh'). A `form` of `mesh` takes the kind of mesh from the name. The `material` field is kept as written, as `schema:material` on the collector.

- **A percent value is published with a percent unit, and a basis its unit states is kept.** The unit map gave `%` the class `WeightPercent` and `vol%` the class `VolumePercent` as their units. Both are quantities in domain-electrochemistry, not units, and `percent`, `pct`, `wt%` and `wt.%` all folded into `%`, so a state of charge of 50 % was published as a weight percent. `%` and `vol%` now name `PercentUnit`, the only percent unit in the pinned closure, in the unit map (0.6.0), `CONTEXT_UNIT_SYMBOLS`, the flat `records.context.json` and the Create page, as they already did in v1. `%`, `percent`, `pct` and ` %` behave the same, and validation accepts `pct` wherever it accepts `%`. On a key that is not a fraction, `wt%` and `wt.%` add `WeightPercent`, and `vol%`, `vol.%` and `v/v%` add `VolumePercent`, as an extra class of the quantity, where the two classes mean what they say. `ws.import_()` reads the basis back from that class, and reads the old `WeightPercent` and `VolumePercent` unit IRIs back as `%` and `vol%`. The Create page also writes `mAh/g` and `mAh/cm2` as the EMMO units the closure has, instead of domain-electrochemistry IRIs that do not exist.

- **Porosity, mass fractions and volume fractions go through the shared quantity path.** The fraction emitter rescaled a percent to [0, 1] only when the unit was exactly `%`, so `percent`, `wt%`, `vol%` and the other spellings kept values from 0 to 100, published as weight or volume percents. It read only `value` and `unit`, so a fraction given as `typical_value` or `value_text`, in `unit_text`, or measured under conditions lost them, and every fraction was a `ConventionalProperty`. The three keys now use the node builder every other quantity uses. A percent in any spelling rescales to [0, 1] with `UnitOne`, bounds and standard deviation included; `value_basis: Measured` gives `MeasuredProperty` and the measurement's conditions; text is kept; and the node carries `skos:prefLabel` like the rest. A basis that contradicts the key, `vol%` on a mass fraction or `wt%` on a volume fraction or a porosity, gets the warning `semantic.percent_basis_mismatch` from the emitter and from validation, under every policy.

- **A quantity given as a range keeps its bounds in JSON-LD.** The shared quantity emitter read only `value` and `typical_value`, so a range or a single bound became a typed EMMO node with a unit and no number, and nothing warned: a pulse charging current given only as a maximum (`{"max_value": 10, "unit": "A"}`) was published as a `MaximumPulseChargingCurrent` with no value, by `record_to_jsonld` and in the deposit graph alike. Every quantity node now carries `schema:minValue` and `schema:maxValue`. A bound given alone is also the number where the curated property map flags the class as that bound (`bound: max` on the Maximum and Upper classes, `bound: min` on the Minimum and Lower ones), so that pulse current is a `MaximumPulseChargingCurrent` of 10 A; any other range has no number. A quantity with no number, bound or text is left out with the warning `semantic.quantity_not_emitted`, and `ws.import_()` reads the bounds back. It reads a number equal to the only bound as that bound alone only on a class flagged as that bound, so a nominal capacity stated as both `value` 3.0 and `max_value` 3.0 keeps its number.

  The equipment emitter dropped every property without `value` or `value_text`, so the MC3000 example lost 4 of its 12 properties (its current, capacity and temperature ranges), and it ignored `typical_value` and `unit_text`. Equipment specs, equipment units, a test's conditions and the conditions and safety limits of a test protocol now give every field as `schema:value`, `schema:minValue`, `schema:maxValue` and `schema:unitText`; a protocol wrote a range there as a JSON string. A channel emits its `property` block, which it ignored.

- **The `@type` check judges a document against its own context, for every record type.** The check that refuses a bare `@type` accepted a union of every mapping table, whether or not any context defined the token: format and chemistry slugs such as `coin` and `li-metal`, the free-text notes in `entity_type_map.json`, labels such as `Capacity` that only the candidate property map named, and a hand-kept list that included `JellyRoll` and `PowerCapability`, which no context defines. A document typed with one of them passed, and its RDF named a machine-local IRI such as `file:///.../coin`. The check now reads the document's own `@context`: the bundled v1 for the hosted URL, an inline context as written, and the EMMO domain-battery context for a material or component, with nested, property-scoped and null contexts applied as a JSON-LD processor applies them. A token passes only as a class term that context defines, and never as a unit term. `record_to_jsonld` now runs the check for every record type, where before only materials, components and parameter sets passed through it, so a cell spec, test, protocol or dataset with an undefined `@type` raises instead of being exported, and `ws.export()` skips that record with a warning. `jsonld.type_term_unknown` stays an error under every policy, and every packaged example emits only defined terms in both context modes.

- **A parameter set about an LTO or LMO material is typed with classes the v1 context defines.** A parameter set whose target is a material kind types that target with the kind's class from `material_kinds.json`. The v1 records context lacked `LithiumTitanate` (`lto`) and `LithiumManganeseOxide` (`lmo`), so the target's `@type` expanded against wherever the document was read, and once `record_to_jsonld` checked every type against the document's context it refused such a parameter set. v1 now takes the class of every material kind, and a governance test fails if a kind's class is missing from it.

- **A quantity value that is not a number is published as text.** The quantity schema allowed `value` to be a string when the source value was not purely numeric, and the emitter copied it into `hasNumberValue` as a string, so a component thickness of `"about 500"` was published as text where a number belongs. The records contexts now type `hasNumberValue` as `xsd:double`, which would have made that string an ill-typed double. The schemas now refuse text in `value` (see Changed). For a quantity that skipped validation, the shared quantity emitter publishes any string in `value` or `typical_value` as `hasStringValue`, beside `value_text`, and never as a number, not even `"3.6"`. It warns `semantic.value_text_only`, and a single bound is never taken as the number in its place.

- **`ws.import_()` reads a cell spec's mass, thickness and volume back under the keys a cell spec accepts.** The importer read each property class back as the first curated key for it. For three classes that key is not a cell-spec property: `Mass` came back as `cap_assembly_weight`, `Thickness` as `foil_thickness` and `Volume` as `available_volume`, so the imported record failed schema validation on the next `ws.save()`. A class that several keys share now reads back as the first of them the cell-spec schema accepts.

- **Celsius temperatures are typed as degree Celsius, not as the programming language C.** Every temperature given in `°C` or `degC` was published with `hasMeasurementUnit` `https://w3id.org/emmo#EMMO_36a9bf69_483b_42fd_8a0c_7ac9206320bc`, which is EMMO's class for the programming language C (a CompiledLanguage). The curated unit map had the right class, `https://w3id.org/emmo#DegreeCelsius`, but a hand-kept table and the candidate map overrode it, and the records contexts bound the `degC` term to the same wrong IRI. The emitter now takes the curated map first, then the hand-kept aliases, then the candidates, and all of them say `DegreeCelsius`. `ws.import_()` still reads the old IRI back as `°C`.

- **Records written by a release candidate or a development build validate.** Every record's `provenance.battinfo_version` carries the version of the build that wrote it, and the schemas accepted only X.Y.Z with an optional hyphenated suffix, so a record from a `0.8.0rc1` or `0.8.0.dev1` build failed validation and `ws.save()` refused it. The pattern now also takes PEP 440 versions (`0.8.0rc1`, `0.8.0.dev1`, `0.8.0.post1`, `0.8.0+local`) and still takes the hyphenated form. It changes in the provenance module, in the 23 other schemas that carry their own copy of it, in the envelope version of `battinfo.base.schema.json` and in the cell-spec profile's provenance fragment, and the descriptions no longer call it semantic versioning. The served schemas change in place, before the release; until the registry takes the new copies, it still refuses a submission stamped with such a version.

- **The release version is set in one place, and a test fails when a copy of it disagrees.** The version was typed by hand into `src/battinfo/__init__.py`, `battinfo.ttl`, `CITATION.cff`, `SECURITY.md` and `tests/installed_smoke.py`, and nothing checked that they agreed. `scripts/set_version.py X.Y.Z` now writes every copy and reruns the two generators whose output embeds the version (`docs/records/` and the website showcase); `--date` sets the release date in `CITATION.cff` and in the release's `CHANGELOG.md` heading. The other copies take the base version, so setting a release candidate or a rehearsal build such as `0.8.0rc1` or `0.8.0.dev1` changes only `__version__` and the generated files, and `battinfo.ttl`, `CITATION.cff` and `SECURITY.md` keep naming 0.8.0. `--check` changes nothing and fails on any disagreement, and the test suite runs it. `tests/installed_smoke.py` no longer pins `0.8.0`: it checks that the installed distribution has the version of `battinfo.__version__`, reading `0.8.0-rc1` as the wheel records it (`0.8.0rc1`), and it imports `load_publication` and `build_index` from their own modules instead of through the deprecated top-level names. Because `pyproject.toml` now lists `src/battinfo/__init__.py` among uv's cache keys, `uv sync` and `uv run` reinstall an editable checkout when the version changes, so the comparison also holds in a development environment.

- **The v1 records context term for the open-circuit voltage temperature coefficient names that quantity.** `TemperatureCoefficientOfTheOpenCircuitVoltage` expanded to `electrochemistry_3b938708_…`, the IRI of `CoatingThickness`, so entropic coefficients published through it read as coating thicknesses. It now expands to `electrochemistry_3bb5ae23_…`, the class with that label in domain-electrochemistry 0.39.0. No emitter uses the term since `entropic_coefficient` moved to `TemperatureCoefficientOfTheOpenCircuitPotential`, but the hosted context still defines it.

  Both are corrected in place in `records.context.v1.json` (the `degC` term and this one), under the same pre-release ruling that corrected eight v1 terms before (`PRE_RELEASE_CORRECTIONS` in `scripts/gen_context.py`); no release has shipped v1, and after 0.8.0 a change of meaning needs a v2 context. Records published before these fixes carry the wrong IRIs until the registry re-renders them.

- **`hasNumberValue` carries finite numbers only.** The JSON-LD emitters wrote a quantity's `value` as `hasNumberValue` whatever it held, so text in a record that skipped validation became a string where a number belongs, and a `%` fraction held as text was converted and scaled. Text now goes to `hasStringValue`, as `value_text` does, and is never converted; NaN, infinities and booleans are not written as numbers. A component quantity given only as `value_text`, such as a mass fraction of an active material, was left out of the export; it is now written as `hasStringValue` too. The BattINFO Converter importer put a `hasStringValue` into a quantity's `value` and now reads it into `value_text`. `ws.import_()` reads a unit that has no IRI from `schema:unitText` instead of writing an empty unit, and reads a `hasStringValue` beside a number into `value_text`.

- **Unit checks accept the spellings the JSON-LD export reads.** `µm` with the micro sign, the symbol the unit map uses, failed strict validation on cell dimensions and particle sizes, and so did `g/cm³`, `m²/g`, `g/cc` and `℃`; a pair of limits in `°C` and `degC` was refused as two different units. A unit now goes through the export's `normalize_unit_symbol` before it is compared, which also reads the ohm sign (U+2126) as `Ω` and the kelvin sign (U+212A) as `K`, so those two get unit IRIs in JSON-LD as well. The plausibility bound for a specific capacity in `Ah/kg` was a thousand times too low (1 Ah/kg is 1 mAh/g), so graphite's 372 Ah/kg drew a warning; it now equals the `mAh/g` bound.

- **Each spec property accepts units of one dimension.** `specific_energy` accepted `mAh/g`, a charge per mass, and `battinfo properties show specific_energy` offered it as the example; it accepts `Wh/kg` only. The current keys accepted `C`, which on a datasheet is a C-rate: it is refused, with a hint to give the current in A or to state the rate as `charging_c_rate` or `discharging_c_rate` in the conditions of the value it applies to. `self_discharge_rate` accepted a bare `%` next to `%/month` and other rates per unit of time; a percentage with no time base is now refused. Nine cell-spec properties had no unit check and accepted any unit: `charging_cutoff_voltage`, `upper_voltage_limit`, `typical_capacity`, `maximum_pulse_charging_current`, `maximum_pulse_discharging_current`, `operating_temperature_min`, `operating_temperature_max`, `electrode_area` and `external_surface_area`. Each now accepts the units of its dimension. `cycle_life` accepts `1`, the unit the cylindrical cell-spec template writes, as well as `count`. No record in the 13 October 2026 corpus scan uses a unit these rules newly refuse.

- **Specific and areal capacities, conductivities and pressures get EMMO unit IRIs.** The unit map had no entry for `mAh/g`, `Ah/kg`, `mAh/cm2`, `S/cm`, `kPa` or `MPa`, though the pinned EMMO closure defines all six, so the JSON-LD export wrote these units as text (`schema:unitText`) with no `hasMeasurementUnit`. That was the case for the specific capacity of 11 packaged material specs, the areal capacity of 2 electrode specs and, in the 13 October 2026 corpus scan, 122 values: 114 areal capacities in `mAh/cm2` and 8 theoretical capacities in `mAh/g`. The six now map to `MilliAmpereHourPerGram`, `AmpereHourPerKilogram`, `MilliAmpereHourPerSquareCentiMetre`, `SiemensPerCentiMetre`, `KiloPascal` and `MegaPascal` (unit map 0.5.3), so none of these values draws the new `semantic.unit_unmapped` warning. The v1 records context gains the six unit names as terms and changes none, and `assets/vocab/emmo-labels.ttl` gains their labels. When that warning offers a unit-map symbol for a property without a unit check, it never offers one that could change what the unit means: not a mega unit for a milli one or the reverse, so a viscosity written `mPa` is not told to write `MPa`, and not another case of a one-letter symbol, so `M` (molar) is not told to write `m` (metre), nor `S` (siemens) `s`.

- **`battinfo.q()` and `battinfo.quantity()` write the range keys the quantity schema names.** They wrote a typical value, a minimum and a maximum as `value_typical`, `value_min` and `value_max`, keys no record schema has, so `battinfo.q(min_value=2.5, max_value=4.2, unit="V")` failed validation wherever it was used. They now write `typical_value`, `min_value` and `max_value`; the arguments are unchanged. `battinfo.api.query_cell_specs` read the old spelling, so a cell spec whose capacity or voltage was given only as a typical value or a range showed no number for it and was dropped by every range filter on it. `derive_cell_spec` renamed a library record's `typical_value`, `min_value` and `max_value` to the old spelling, so the cell spec it derived from the packaged A123 library record failed strict validation; it now keeps the keys as they are.

- **A record's own licence survives `ws.save()`.** The workspace licence set with `ws.license()` filled in a dataset that had none, but on every other record type it replaced the record's own, so a parameter set added with `license="cc-by-4.0"` in a workspace whose default was `cc0-1.0` was saved, published and submitted as `cc0-1.0`. The workspace licence now fills in only a record that states none, for every record type, as the `ws.license()` docstring says. Changing it still re-stamps the records of the session that take the default.

- **Component references accept the superseded `material-spec/` and `electrode-spec/` IRIs.** The namespace consolidation under Changed promises that the superseded `*-spec/` IRIs stay accepted as input. Record-level references kept that promise, but `material_spec_id` in the material-component, current-collector and electrolyte salt modules, and `electrode_spec_id` in the electrode module, accepted `spec/` only, so the 11 electrode-spec and electrolyte-spec records 0.7.0 wrote failed validation. These four fields now take the old namespace of their own kind as well; a reference to another kind is still refused. This widens served schemas in place, so [the erratum to section 11.1 of IDENTIFIER_POLICY.md](IDENTIFIER_POLICY.md#erratum-changes-made-in-place-before-080) lists it.

- **`size_code` descriptions give the R/P form that validation enforces.** Strict validation takes a size code that starts with `R` or `P`, such as `R18650`, `R2032` or `P20/50/50`, as the importers, the library records and the guides write it. The cell-spec schemas, `CellSpec.size_code` and the generated record pages described it with `'18650'`, `'21700'` or `'CR2032'`, which it refuses. They now give the R/P form and say that the full designation (`CR2032`, `INR18650`) goes in `iec_code`. The housing case's `size_code`, which is not checked, no longer claims the cell spec's convention, and the coin and cylindrical research cell-spec examples use `R2032` and `R18650`, so they pass strict validation.

- **`load_publication_package()` reads units back as they were written.** The publication-package reader (`load_publication_package`, `BattinfoBundle.from_jsonld`) matched the end of a unit IRI, so `MilliAmpereHour` came back as `Ah`, `MilliVolt` as `V` and `MilliGram` as `g`, each a thousand times too large, and `CentiMetre` came back as the raw IRI. It now looks the IRI up in the reverse of the unit tables the JSON-LD export uses, which `battinfo.jsonld.unit_symbol_for_iri()` makes public. An IRI no table names is kept whole, with a warning; a `schema:unitText` is read; a `hasStringValue` comes back as `value_text`, and text in `hasNumberValue` is migrated as `ws.import_()` migrates it. `ws.import_()` uses the same lookup, so a temperature comes back in `°C` (it was `degC`) and a unit only the records context names, such as `emmo:KiloWatt`, as `kW` instead of `KiloWatt`, and an IRI no table names is kept whole with the same warning instead of being cut at its first colon. The reader still recognises seven property classes only and gives the chemistry as `unknown`.

- **The BPX export of a cell spec reads `unit_text` and never takes a value without a unit as SI.** `to_bpx` read only a property's `unit` and wrote a property without one as if it were in the unit BPX states, so an electrode area of 168 with `"unit_text": "cm2"` became 168 m², and a mass of 76 in `g` gave a density a thousand times too high, both with `complete=True`. The export now reads `unit_text` when there is no `unit`. A property with no unit, or with only a `unit_code`, is left out and named in the warnings, and so is one that has only a typical value, a range or text, which the export skipped without a word; either way the result is not `complete`. A parameter-set claim whose quantity gives `unit_text` is converted from that unit.

- **Power-to-energy ratios, powers in kW and mW, `mm2`, `mm3` and `day` get EMMO unit IRIs.** Validation accepts `W/Wh` on `power_energy_ratio`, where `battinfo properties show` offers it as the example, `kW` and `mW` on powers, `mm2` on areas, `mm3` on volumes and `day` on `calendar_life`. The unit map had no entry for them, though the pinned EMMO closure defines each, so the JSON-LD export wrote them as text (`schema:unitText`) and validation warned `semantic.unit_unmapped`. Unit map 0.5.4 maps them to `electrochemistry:WattPerWattHour`, `KiloWatt`, `MilliWatt`, `SquareMilliMetre`, `CubicMilliMetre` and `Day`. The v1 records context gains these six names as terms and changes none, and `assets/vocab/emmo-labels.ttl` gains their labels. `days` on a calendar life is read as a spelling of `day`, and the warning names `day`. Two example units the CLI offers still have no unit IRI, because the closure has no unit for them: `year` on `calendar_life` and `%/month` on `self_discharge_rate`.

- **One workspace's credentials no longer reach another.** Opening a workspace exported its credentials file and never overwrote a variable that was already set, so the first workspace opened in a Python session lent its API key, workspace and publisher ids and Zenodo token to every workspace opened after it. Those workspaces submitted, deposited and approved as the first one, and when the registry profile lookup failed, `ws.login()` saved the first workspace's ids into their own credentials file, so the wrong identity survived a restart. Each workspace now reads only its own file. `ws.login()` saves the key it is given and the ids the registry returns; when the registry cannot be asked, it keeps the ids the workspace has and saves the defaults for any it lacks, never an id it found in the environment. `ws.zenodo()`, `ws.upload()`, `ws.approve()` and the registry calls find a token that is only in the workspace's file.

- **`battinfo` requires pydantic 2.11 or later.** It declared `pydantic>=2.7`, but `import battinfo` and the `battinfo` command fail with an `ImportError` on pydantic 2.7.0 to 2.10.3, which do not export `ModelWrapValidatorHandler` from `pydantic`, and the generated record models set two `ConfigDict` keys, `serialize_by_alias` and `validate_by_name`, that pydantic ignores before 2.11. A test now checks that `uv.lock` records the requirements `pyproject.toml` declares, because CI installs the lock with `--frozen`, which does not notice a stale one.

- **A deposit is published to Zenodo only after the SHACL shapes have checked it.** The check `ws.zenodo(publish=True)` makes before it mints a DOI includes the SHACL publication shapes, but pyshacl was only in the `dev` extra, and when it could not be imported the check skipped the shapes without a word: a plain install could publish a deposit that a full install refuses, and `ws.preview_jsonld()` printed PASS. pyshacl is now a core dependency; it is pure Python and loads only when a check runs. `rdflib>=7.6` is declared, since pyshacl's `owlrl` requires it, and pyshacl 0.40.1 holds rdflib below 8 (listed under the known limitations). When the shapes still cannot check a deposit graph, because pyshacl cannot be imported, the shapes file is missing or pyshacl fails, the publisher policy reports an error (`publication.shacl_unavailable`, `publication.shapes_not_found` or `publication.shacl_runtime_error`), so `ws.zenodo()` refuses to publish and the preview lists the error instead of PASS; the other policies report a warning. QUICKSTART step 4 shows the output of a plain install, which no longer has the `shacl.unavailable` warning.

- **The batch commands find the cell specs packaged with battinfo when it is installed from a wheel.** `battinfo batch init`, `battinfo dataset process` and `battinfo batch package` looked for the packaged cell-spec library under a `src/battinfo/` folder that only a source checkout has. From a wheel, `batch init --cell-spec "Energizer CR2032"` found no cell spec, `dataset process` stopped with "'type_record' is a required property", and a batch started from a cell-spec IRI got a cell spec with nothing but that IRI, which `batch package` wrote into the package under the real IRI. The library is now found from the installed package (`battinfo.api.PACKAGED_LIBRARY_CELL_SPEC_DIR`, which `battinfo.publication.DEFAULT_CR2032_LIBRARY_SPEC` also uses), and a cell spec that neither it nor `./.battinfo/library/cell-spec` holds stops all three commands with an error that names the IRI, both folders and `battinfo library save cell-spec --no-sync-packaged-copy`, which saves it to the local library without also writing a copy under `./src/battinfo/`. `tests/installed_smoke.py`, which CI runs against the built wheel, now runs the three commands.

- **The package metadata names Python 3.13 and 3.14, and CI tests them.** CI ran the tests on Python 3.11 and 3.12 only, and the classifiers stopped at 3.12 as well, although battinfo works on 3.13 and 3.14. CI now runs the whole suite on 3.11 to 3.14, on Linux and Windows, and the classifiers name all four. Python 3.15 stays undeclared: on Windows without a C compiler a core install fails while building PyYAML, which has no wheels for 3.15 yet, as the known limitations say.

- **The lowest dependency versions battinfo accepts are tested.** The floors in `pyproject.toml` become permanent once a release is on PyPI, but every CI job installed the newest versions, which is how the wrong pydantic floor went unnoticed. A new CI job installs the lowest version of each core, `publish` and `processing` requirement on Python 3.11, fails unless each one is exactly its declared floor, and runs the installed-package smoke test and the tests that use those packages. The `rich` floor goes from 13.7 to 13.8, the lowest release `typer` 0.27.0 accepts.

- **Dependabot no longer raises the declared minimum versions.** Its updates rewrote lower bounds in `pyproject.toml` to the newest releases, and had raised those of `typer`, `pyld`, `pandas`, `pyarrow`, `matplotlib`, `plotly`, `rocrate` and `boto3`, and of the `setuptools` build requirement. It now updates only `uv.lock` and leaves the build requirements alone, so a floor moves only when battinfo needs the newer release.

- **Only a pushed version tag publishes to PyPI.** A manual run of `release.yml` with `target=pypi` uploaded to PyPI from any branch, skipping the check that the tag names the built version, and a manual run on a tag uploaded to PyPI whatever target it was given. The PyPI upload and the draft GitHub Release now run only for a pushed `v` tag, and a manual run can target TestPyPI only. The draft release of a pre-release tag such as `v0.8.0rc1` is marked as a pre-release, and the PyPI upload skips files PyPI already has, so a run that stopped part-way through the upload is finished by re-running it. A test reads `release.yml` and checks these conditions for each kind of run, and CI lints every workflow file with actionlint.

- **A release waits for the built wheel to install in empty environments, and a final release for the hosted files to match it.** `release.yml` ran only the CI suite before an upload. It now also runs `install-smoke.yml`, which installs the built wheel with stock pip on Python 3.11 and 3.14, on Linux and Windows, core-only and with `[processing]`, and runs the Quickstart, a conversion and `battinfo --help`. A new check compares the v1 records context, every JSON Schema and the record vocabulary that w3id serves with the copies in the tagged commit; a difference stops the upload of a final release, and a TestPyPI rehearsal or a pre-release tag only reports it. When w3id or the registry does not answer, the check stops asking after a time limit and still reports which files it could not fetch, so an outage cannot make the job time out and skip the upload of a pre-release. In a release run the install gate's git URL install takes the commit being released rather than `main`. A daily workflow checks that the hosted v1 context still holds every term of the last release with the same value, so a registry deploy or rollback that drops or changes one turns it red, while terms added on `main` since then do not. The Zenodo sandbox run of the release checklist is a script, `scripts/zenodo_sandbox_check.py`, run by hand and never in CI.

- **A release candidate's documentation no longer replaces the stable documentation.** The docs deploy copied the docs of every `v` tag over `stable/`, so pushing `v0.8.0rc1` would have made the candidate's docs the stable ones for the whole soak, and a patch release of an older line would have replaced the docs of a newer one. A pre-release tag now gets only its own folder. A final tag `vX.Y.Z` updates the version switcher, and `stable/` too when it is the newest final release. Deploys also run one at a time, so the deploy of a tag is no longer refused when the deploy of `main` pushes first.

- **The package metadata names every licence in the wheel and links to the documentation site.** The licence was declared as `Apache-2.0` only, although the wheel also ships the EMMO-derived context files and labels (CC BY 4.0) and five BPX example parameter sets (MIT), as NOTICE says. It is now `Apache-2.0 AND CC-BY-4.0 AND MIT`. The Documentation link went to the `docs/` folder on GitHub and Homepage to the repository; they now go to the rendered docs (https://big-map.github.io/BattINFO/, which forwards to the newest release) and to https://battinfo.org, and the Changelog link names the release's tag, which `scripts/set_version.py` moves with the version. "Battery Pass" is no longer a keyword in `pyproject.toml` or `CITATION.cff`. The `Typing :: Typed` classifier is dropped until mypy checks every module: `py.typed` still ships, but the modules listed with `ignore_errors` in the mypy settings are not type-checked.

- **The sdist leaves out the tests, and the built distribution is checked before an upload.** The sdist carried the test files but none of the fixtures, docs and scripts they read, so its tests could not run. It now leaves them out, and the tests run from a checkout of the release tag. `scripts/check_distribution.py`, run in CI and in the release build, checks that the wheel and the sdist carry the licence expression, project URLs, keywords and classifiers of `pyproject.toml`, which an index keeps as uploaded, and that the sdist has no `tests/` folder.

- **Every deprecation warning names the release that removes the old name, 0.9.0.** The warnings for retired class names, `battinfo.Workspace` and the names moving off the top level said "one release after 0.8", and the one for the generated component wrappers, such as `battinfo.create_separator_spec`, named no release. All of them now say the name will be removed in 0.9.0, as the deprecation policy in CONTRIBUTING.md asks.

- **The ontology is published at its w3id IRIs with each release.** https://w3id.org/battinfo served a `battinfo.ttl` from 2024 that imports domain-battery 0.13.0-beta, and https://w3id.org/battinfo/0.8.0 led to a missing file, because no release step copied the ontology to GitHub Pages. The docs deploy of a final tag now puts `battinfo.ttl`, with a short `battinfo.html` for browsers, in `battinfo/versions/X.Y.Z/`, where w3id looks for that version, and at the root of the site when the tag is the newest release. A tag whose `battinfo.ttl` names another version gets its docs but not the ontology, and the deploy job fails. `scripts/check_hosted_files.py --ontology-routes` checks where the ontology IRIs lead before a tag (https://w3id.org/battinfo/latest still leading to the `master` branch is reported as pending until a perma-id change moves it to `main`, and does not fail the check), and `--ontology`, which `hosted-files.yml` runs every day, checks that they serve the last release's file. The versionIRI, https://w3id.org/battinfo/0.8.0/battinfo, resolves once the registry routes it. The ontology no longer declares the ConformanceStatus concept scheme: no record or emitter used its IRIs, and none of them resolved.

- **`battinfo.workspace()` honours `BATTINFO_REGISTRY_URL`.** The default `registry_url` was the production registry itself, so the variable `battinfo.registry.Registry()` reads was ignored, and a workspace meant for a staging registry sent its submissions and API key to production. Left out, `registry_url` is now `BATTINFO_REGISTRY_URL` from the environment, then from the workspace's `.battinfo/credentials`, then the production registry. It is looked up each time it is used, so a URL written into the file while the workspace is open takes effect at once, and `ws.login()` prints the registry it asked. On a workspace opened with `registry_url=None`, `ws.login()`, `ws.whoami()` and `ws.status()` no longer fall back to production: like `ws.submit()`, they use `BATTINFO_REGISTRY_URL` or a `registry_url=` passed to the call, and otherwise raise an error that says so (`ws.whoami()` prints the identity it knows locally instead).

- **The README, which is also the PyPI page, no longer promises Battery Pass output.** It showed a Battery Pass badge and said the JSON-LD was Battery Pass-compatible, which 0.8.0 does not produce. The badge and the claims are gone; the acknowledgement stays. The package keywords and `CITATION.cff`, which feeds the Zenodo record, no longer list Battery Pass either.

- **The README says which JSON-LD is valid RDF, and names classes that exist.** It said every published record is valid RDF. It now names the outputs that are, `record_to_jsonld`, `ws.export` and the Zenodo deposit graph, and says that `ws.export` writes only a workspace's cell specs, cells, test specs, tests and datasets; the known limitations say what a record's IRI serves instead. Its type-stacking example named `LithiumIronPhosphateBattery`, which no ontology defines, and listed `LithiumIonGraphiteBattery` as if the LFP chemistry implied it. It now lists the classes the emitter writes, `LithiumIonIronPhosphateBattery` among them, and says the graphite class comes from `negative_electrode_basis`. The glossary, "How BattINFO is built" and the battinfo.org example gallery had the same wrong class name.

- **The README, CONTRIBUTING.md and the docs say the record models are written by hand.** The README and CONTRIBUTING.md said the pydantic models are generated, and "How BattINFO is built", the Python API page and the workspace guide called them the single source of truth and said `bundle_generated.py` is generated from LinkML. The models are hand-written in `bundle.py`: the JSON Schema is the save-time contract, and `tests/test_schema_model_parity.py` checks that every schema property can be reached from the models. The Makefile's `gen-pydantic` target is removed. The locked linkml has no `--pydantic-version` option, and the target would have overwritten `bundle_generated.py`, which has been edited by hand since it was generated.

- **`battinfo.SpecValue` is off the curated top level.** It is a class of the LinkML-generated layer in `bundle_generated.py`, not a record model, so `battinfo.SpecValue` now issues a `DeprecationWarning` and is removed in 0.9.0; import it with `from battinfo.bundle_generated import SpecValue`. The record models take plain quantity dicts such as `{"value": 2.5, "unit": "Ah"}`.

- **QUICKSTART step 4 runs in any shell.** It was a PowerShell command, with a Windows path to the executable and a backtick line continuation, so it failed in bash, and its expected output showed a Windows path. It is now one `battinfo validate` line that names the record step 1 writes, whose IRI is the same on every machine, and the expected output shows the POSIX path. A test runs step 1 and then that line as written.

- **The issue templates lead somewhere.** The issue chooser sent questions to GitHub Discussions, which are turned off for the repository, and blank issues are off too, so a question had nowhere to go; a question template takes them now. The bug report template asked for `battinfo --version`, which the CLI rejects, and now asks for the output of `python -c "import battinfo; print(battinfo.__version__)"`.

- **`battinfo dataset` says it is experimental.** Its init, process and publish flow cannot complete in 0.8.0, so the help of the command group and of `battinfo dataset publish` says so and points to `ws.zenodo()`, and the known limitations list it. The contribution template no longer offers a `--registry` option that `battinfo dataset publish` does not have, or a `dist/` folder that `battinfo dataset process` does not write, and the README no longer says that `battinfo dataset` runs the same steps as `battinfo push`.

- **The `battinfo.ws` module example runs.** It passed a protocol name to `ws.add("test", ...)`, which raises; it now loads a test spec with `ws.load(...)`, works offline, and the doc-snippet check runs it. The error for a plain-string `spec=` pointed at a `test-protocol/` IRI namespace that does not exist; test specs are minted under `spec/`.

- **The May 2025 office-hours notebook `demo/demo.ipynb` is removed.** It imported the deprecated `battinfo.Workspace`, called a method 0.8.0 does not have, and its stored outputs held a personal path. The six tutorials in `docs/guides/` cover the same ground.

- **The Battery Pass mapping target and validation profile are removed.** `battinfo map` defaulted to a `batterypass` target that was not Battery Pass data: it added one placeholder type in an unregistered namespace, on the document next to `@graph`, which moves the record's triples out of the default graph. `battinfo map` now defaults to `domain-battery`, and the `batterypass` target fails with a message that says it was removed. The `batterypass` validation profile and its example fixture are gone as well. The profile schema stays at `https://w3id.org/battinfo/schema/profiles/batterypass.schema.json` with its description marked withdrawn, and the base schema no longer gives `batterypass` as its example profile; both edits change descriptive text only, so every record validates as before. A Battery Pass crosswalk is listed as in development in [Scope and capabilities](docs/scope.md).

- **`battinfo map` no longer writes an empty document for a record it cannot map.** For cell, test spec, test, dataset, equipment spec, equipment, channel and organization records, `battinfo.transform.to_jsonld` fell through to the emitter of the old base-profile envelope and returned a `schema:Dataset` with no `@id` and nothing from the record, and `battinfo map` wrote it and exited 0. `to_jsonld` now raises a `ValueError` that points to `battinfo.record_to_jsonld`, which emits every record type, and names the type to pass; `battinfo map` exits 2 and writes nothing. A document that is neither a record nor the base-profile envelope, a cell spec, electrode or cell descriptor without `schema_version`, and a file that is not a JSON object are refused the same way, and the message suggests `record_to_jsonld` only where that call emits the record. `battinfo library build-rdf` names the library file it refused. The tests that emitted every example or imported record through `to_jsonld`, and the interop scorecard, counted the empty documents as passes; they now check that the JSON-LD has a node for the record.

- **The docs say `battinfo.publish()` takes a cell spec only, and its error names the function to use instead.** The scope page, AGENTS.md, the workspace guide and the Python API page said it published all five record models. Passing a `Cell`, `TestSpec`, `Test` or `Dataset` raised a `TypeError` that sent you to `publish_publication_package`, which needs a cell spec, cell, test and dataset together. The error now names the function that saves that record and mints its IRI (`save_cell_instance`, `save_test_spec`, `save_test` or `save_dataset`), or `battinfo.workspace()`, and `to_record()` on one of those models without an id gives the same advice instead of pointing at `build_publication_package` or `publish()`. The `publish()` docstring now describes `obj` and `destination`, and the Python API page documents the five `save_*` functions. The deprecated `publish(cell_spec=..., ...)` form still works until 0.9.0.

- **The docs home page shows the flagship record and the JSON-LD the library writes for it.** Its JSON and JSON-LD tabs were written by hand, and the JSON-LD showed a model from before 0.7.0 under a context URL that returns 404. The tabs now include `examples/cell-spec/A123__ANR26650M1-B.json` and `web/public/jsonld/cell-spec.jsonld`, which `scripts/gen_web_jsonld.py` writes with `battinfo.record_to_jsonld` and a test keeps current. The Python tab says that its snippet mints its own IRI, and the doc-snippet check runs it.

- **The tutorials run from a pip install.** Tutorials 1 and 4 read the flagship record and the property map through paths into the repository, and tutorial 6 copied a NEWARE export from `docs/guides/data/`, which the wheel did not ship. They now read the copies inside the package with `importlib.resources`, and the NEWARE sample has moved into the package as `battinfo/data/samples/neware-sample.csv`. The README's "Open in Colab" badge is removed: it opened tutorial 1 from main in a notebook without BattINFO, so the first import failed. Getting started now gives the `%pip` lines that install BattINFO in a hosted notebook.

- **`battinfo config set` no longer wipes a config file it cannot read.** A `~/.battinfo/config.yaml` that was not valid YAML read as empty, so `battinfo config set` replaced it with the one value it was setting and the stored Zenodo token, creator and community were lost, while `battinfo config show` said there was no config file. Now `config set` refuses and names the file, `config show` reports what is wrong with it, and `battinfo push`, `battinfo batch package` and `battinfo batch upload`, which take their defaults from the file, stop before doing anything. In Python, `battinfo.config.load_user_config()` still returns an empty dict for such a file but now warns, naming the file, and `load_user_config(strict=True)` raises `UserConfigError`. The file is written to a temporary file in the same folder and then renamed, so a failed write leaves the old one in place.

- **Files that hold secrets are readable by their owner only, and `battinfo config` masks secrets.** `ws.setup()` created `.battinfo/credentials`, `battinfo config set` wrote `~/.battinfo/config.yaml`, and `battinfo registry bootstrap --api-key-file` wrote the new publisher's API key, all with the default permissions, so on a shared Linux or macOS machine other users could read the API keys and Zenodo tokens in them. All three are now mode 0600 (Windows has no such mode), `ws.setup()` also restricts a credentials file that already exists, and `ws.login()` writes the file with that mode from the start. `battinfo config set` and `battinfo config show` show only the last four characters of a token, key or password, and none of one shorter than 12 characters.

- **`ws.upload(public=False)` uses the private bucket.** It looked up `R2_BUCKET` first, which the `ws.setup()` template sets to `battinfo-public`, so a private upload went to the public bucket, only without the public-read ACL, and its records got download URLs under `R2_PUBLIC_BASE_URL`. A private upload now takes `R2_BUCKET_PRIVATE` or `bucket=`, raises an error naming them when neither is set, and gives the records `s3://` locations. The template has an `R2_BUCKET_PRIVATE` line.

- **`battinfo registry bootstrap` works with its default output format.** The default, `--format text`, was refused with "--format must be 'json' or 'table'" only after the tenant, workspace and publisher had been created, so the new publisher's API key was never printed. A second run finds the publisher and gets no key, so the key was lost unless `--api-key-file` was given. The format is now checked before the registry is contacted, and `text`, `table` and `json` are accepted.

- **PyYAML is a core dependency.** `battinfo push`, `battinfo batch init` and `battinfo dataset init` failed on a core install with `No module named 'yaml'`, and `battinfo config set` did too, while a `~/.battinfo/config.yaml` was silently ignored. The package now requires `pyyaml>=6.0.1`.

- **`force=True` and `--force` delete only folders BattINFO created.** `battinfo.publish(..., force=True)`, `battinfo publish cell-spec --force`, `battinfo ingest build --force` and `ingest publish --force`, `battinfo dataset process --force`, `battinfo demo setup --force` and `demo verify --force`, `LocalWorkspace.clone()` and `new_version()` with `force=True`, and `Workspace.build_submission_package(force=True)` deleted the target folder with everything in it. A root pointed at a project folder took its data files and notebooks with it, an ingest build into the evidence folder deleted the evidence, and `clone()` into the workspace's own folder deleted the workspace before copying it. Every recursive delete now goes through one guard, `battinfo._fs_guard`. It refuses the root of a drive, the home folder, the current folder and any folder that holds one of them; a folder that holds a file or folder the command reads, or lies inside one (an ingest build's evidence files, type record and manifest, the workspace a clone copies, a dataset's data file, the `--input` file of `publish cell-spec`); a folder named in a manifest or a record that is not inside its workspace, such as a `dist_dir` of `../x`; and a folder that is not empty and that BattINFO did not create. BattINFO now writes a `.battinfo-generated` file into each output folder it creates. A folder built by 0.7 or 0.8 has no such file. It is recognised by its layout instead (`battinfo-workspace.json`, `battinfo-authoring-workspace.json`, or `index.json` next to `examples/`), and only when everything in it is what BattINFO writes there, so `--force` still rebuilds it after the upgrade. A folder with a common name has to hold what BattINFO puts in it: `inputs/` only the demo's `cycle-life.csv`, `release/` a release workspace, `publication/` a folder with a JSON-LD record for each dataset, and record and report folders such as `examples/`, `library/`, `ontology/` and `dist/` only files under the names BattINFO gives them, such as `examples/cell-spec/cell-spec-<uid>.json` and `dist/validation-report.json`. Any other file in them, JSON or not, stops the delete. `artifacts/` and a dataset's folder in `publication/` hold copies of the datasets' files, and the rest of what they hold is not checked. A project folder that a publish without `--force` once wrote `index.json` and `examples/` into therefore keeps its own `inputs/`, `ontology/` or `dist/`. The `.battinfo` folder where `battinfo.workspace()` keeps a project's records is never deleted, and neither is its `records/` folder or a folder that holds a `.battinfo`, marker file or not. The error names the folder and each file or folder in it that is in the way, and nothing is deleted. `clone()` and `new_version()` also refuse a target that holds the workspace or lies inside it, with or without `force`. The `--force` help texts say what is deleted: `demo setup --force` and `demo verify --force` delete `ROOT/workspace` and `ROOT/release`, not the demo root. Temporary folders go through the same module, and a test fails if another module in `src/battinfo` calls `shutil.rmtree`.

- **`battinfo.publish()` names its parameters.** It took `**kwargs`, so `root`, `force`, `validation_policy` and the registry settings did not appear in `help(battinfo.publish)`, and a misspelt keyword failed with an error about an internal function. They are now keyword-only parameters, and an unknown keyword raises a `TypeError` that names it. The deprecated publication-package form, `publish(cell_spec=..., cell_instance=..., test=..., dataset=...)`, still works and warns with a `DeprecationWarning`, which now says it will be removed in 0.9.0. It accepts the keywords of `publish_publication_package()` only.

- **Equipment added with `ws.add("equipment")` reaches the registry after `ws.save()`.** `ws.add("equipment")` writes the unit, its spec and its channels when it is called, and `ws.save()` then reset the session's list of written records to the files it wrote itself. A session that added a unit, a cell and a test on one of the unit's channels, then saved and submitted, sent the cell and the test but not the unit, its spec or the channel the test points at. `ws.publish()` saves first, so it left them out too, and for a session that only added equipment it refused with "No records were saved in this session". `ws.save()` now keeps what `ws.add()` wrote in that list, so `ws.submit()` and `ws.publish()` send it with the rest. `ws.clear()` still empties the list.

- **A record IRI, a registry response or a workspace manifest can no longer name a file outside the folder it belongs in.** Record files are named after the uid that ends the record's IRI, and nothing checked that it was a uid. On Windows, `ws.load()` of a search hit and `ws.add("test", cell=...)` on a cell only the registry holds wrote the registry's copy of the record wherever an IRI ending in `..\..\victim\planted` pointed, and `save_record(..., validate=False)` did the same with a record's own id. On every system, `publish_record(..., validate=False)` of a record whose IRI ended in `../..` wrote above its target folder, and `Registry.download()` of a registry entry whose id was `../../x` wrote the data file outside the cache. Now only a dashed uid such as `pge5-wer6-2q82-v9k0` names a file: `save_entity_path()` raises `ValueError` for anything else, a lookup by such an IRI opens no file named after it, `ws.load()` and `ws.add()` refuse the registry record and write nothing, and `Registry.download()` refuses the entry before it fetches anything. The paths a workspace manifest names were not checked either. A `dist_dir` of `../outside` made `battinfo workspace validate` write its report there, a `resources.dataset` outside the workspace made `update_release()` rewrite that file, and a `dataset_artifacts` path outside it made the next save of an authoring workspace copy that folder into its artifacts. `dist_dir`, `artifacts_dir`, `paths.*`, `resources.*` and the `dataset_artifacts` paths must now be relative paths inside the workspace, with no drive, leading slash or `..`. A manifest that breaks this fails when it is read (`battinfo workspace validate` reports it), and the error names the field.

- **The page `emit_html_page=True` writes keeps record text inside its script element.** `save_publication_html()` puts the publication's JSON-LD in a `<script type="application/ld+json">` element, and a dataset description holding `</script><script>...</script>` ended that element early and ran its own script in any browser that opened the page. The JSON now writes `<`, `>` and `&` as `\u003c`, `\u003e` and `\u0026`, which a JSON-LD reader decodes to the same text.

- **Submission packages no longer send the local workspace folder to the registry.** The `workspace` block of the packages that `battinfo workspace bundle`, `battinfo ingest publish`, `battinfo dataset publish` and the demo build held `root`, the absolute path of the workspace with the user name in it, and the registry received it with every submission. The packages leave it out, and `submit_publication_package()` drops it from a package built by an earlier version before sending. The local reports still give the folder as `workspace_root`.

- **`--clean-output` deletes only the JSON-LD files the previous library build wrote.** `battinfo library build-rdf --clean-output`, `battinfo library save --build-rdf --clean-output` and `build_cell_spec_library_rdf(clean_output=True)` deleted every `.json` and `.jsonld` file in the output folder before building. With the output folder set to the input folder, that took the cell specifications the build was about to read and any other JSON file kept there, and the build then reported success with no entries. It now deletes only the JSON-LD files that the previous build listed in its manifest, and `clean_output` is refused when the output folder is, holds or lies inside the input folder.

- **NOTICE names the third-party material the package bundles and ships in the wheel.** It lists the EMMO ontology context and terms (CC BY 4.0) and the BPX example files (MIT, University of Oxford), each with its source and holder.

- **A Zenodo deposit keeps data files that share a name apart.** `ws.zenodo()` collected data files by name, so when two datasets each had a `cycling.csv` in their own folder, only the first file was uploaded, in the zipped layout for more than 90 files as well, and the deposit graph and the records rewritten to Zenodo URLs pointed both datasets at it. On Windows and macOS, `Data.csv` and `data.csv` overwrote each other while the deposit was staged, and a data file called `battinfo.json` was overwritten by the deposit graph. The deposit now plans its data files before it contacts Zenodo: one entry per local file, found by its resolved path, so a file that two distributions name is uploaded once, with its size, md5 and sha256 read in one pass. Names are compared ignoring case and Unicode normalisation, and a file whose name is already taken, by another file or by `battinfo.json` or `ro-crate-metadata.json`, gets the first eight hex digits of the sha256 of its path in the workspace in front of its name (`3f2a9c1d-cycling.csv`). The first file keeps its name, so a deposit without such clashes keeps the URLs it had. The upload, the zip archives, the graph's download URLs, the RO-Crate and the record rewrite all take the name from the plan, and each record's `provenance.source_url` follows its own file. Data files are uploaded from where they are instead of being copied first, `ws.preview_jsonld()` names them without reading them, and a test-protocol artifact in a zipped deposit links to the archive that holds it, as data files do.

- **File names are percent-encoded in deposit URLs.** A data file name with a space, `#`, `?`, `%` or a non-ASCII character went into every URL as it was. The upload to the deposit's bucket failed with an uncaught `http.client.InvalidURL` or `UnicodeEncodeError` after the draft already existed, a name with `#` or `?` reached Zenodo cut short there, and the URLs in the deposit graph, the RO-Crate and the rewritten records carried the raw name, which JSON-LD processors drop when it holds a space. Every URL built from a file name now goes through one encoder: the bucket upload, the dataset records' `content_url`, `access_url` and `provenance.source_url`, the graph's `dcat:downloadURL` and distribution `@id`, the RO-Crate file `@id`, the files of the batch package (`build_zenodo_package`) and the public URL of `ws.upload()` to R2. Names stay as they are in `schema:name` and the RO-Crate `name`, and the deposit stores them in composed Unicode form (NFC). An `http.client.HTTPException` or `UnicodeError` raised while a file is uploaded is now a `ZenodoError` that names the file, and it is not retried. A file in a registry record that has no name takes the decoded end of its URL as its name.

- **`ws.publish(zenodo=True)` can publish on Zenodo: a deposit takes its creators from the workspace, and one without creators is refused before anything is sent.** `ws.publish()` had no way to pass creators, and `ws.zenodo()` sent an empty list when it was given none. Zenodo does not publish a deposit without creators, so `ws.publish(zenodo=True)` failed at the publish step every time, after it had uploaded the data files and pointed the records at a draft it did not record. The creators now come from `creators=`, else the workspace contributors (`ws.contributor()`), else the creator set with `battinfo config set creator`. `ws.publish()` takes `creators=` and passes it on. With none of these, `ws.zenodo()` refuses before it contacts Zenodo, and `ws.publish(zenodo=True)` before it saves, checks for a zipped deposit or uploads to R2; it checks for the Zenodo token at that point too. A creator without a name is refused the same way. `ws.preview_jsonld()` and `ws.preview_rocrate()` show the creators the deposit would get, and the preview lists a deposit without any as an error.

- **Metadata Zenodo does not accept stops a deposit before any file is uploaded.** Zenodo answers metadata it does not accept with HTTP 200 and lists the problems under `errors` in the reply. `ws.zenodo()` ignored the list and found out only when the publish was refused. It also sent the metadata after the data files, and wrote `.battinfo/zenodo.json` only at the very end, so a run that failed left behind a draft the next run did not know about, and that run opened another. `ZenodoClient.update_metadata()` now raises a `ZenodoError` that names each field Zenodo lists, for every caller. `ws.zenodo()` runs in this order: the token and the creators, the records, the file plan, the publication check, the deposit (recorded in `.battinfo/zenodo.json`, or `.battinfo/zenodo-sandbox.json` on the sandbox, as an unpublished draft as soon as it exists), the metadata, the data files, the deposit graph and the RO-Crate, the publish (recorded as published), and last the dataset records, pointed at the deposited files. A run that fails after the deposit exists leaves a draft that the next run updates, and the records keep their local files until the deposit holds them and, with `publish=True`, until it is published.

- **ORCIDs given as URLs are no longer doubled in a deposit.** A creator or contributor whose ORCID was given as `https://orcid.org/...` got `https://orcid.org/https://orcid.org/...` as its `@id` in the deposit graph and the RO-Crate, a padded one kept its spaces, and Zenodo was sent the URL where it takes the bare id. The same person given as a workspace contributor and by URL in `contributors=` was credited twice. `ws.zenodo()`, `ws.preview_jsonld()` and `ws.preview_rocrate()` now reduce every creator and contributor ORCID to the bare id, as `ws.contributor()` does, and refuse one that is not an ORCID, naming the person.

- **A Zenodo deposit no longer leaves out a record it cannot convert.** The deposit graph builder skipped a cell, test, test protocol or dataset that failed while its node was built, without a word (only a cell spec got a warning), so a deposit could be published with records missing and no check noticed when nothing else pointed at them. The file plan did the same to a dataset whose distribution list held an entry that was not an object: the rest of its files were left out, and the check for missing data files did not notice either. Every record the graph cannot convert, and every distribution entry that is not an object with a `content_url`, now gets a warning that names the record and the reason. `ws.zenodo()` refuses such a deposit before it contacts Zenodo, for a draft too, and names each record; `ws.preview_jsonld()` lists each as an error and no longer calls such a record not found locally; and `build_zenodo_package()` and `battinfo.publication.publish()` raise a `ValueError` that names them.

- **A Unix time in milliseconds no longer takes its test out of a Zenodo deposit.** Turning a test's `started_at` or `ended_at` into a date failed for a time in milliseconds, past the year 9999 as seconds, and the failure dropped the whole test from the deposit graph. A deviation whose `occurred_at` was an ISO 8601 string, which the schema allows, dropped its test the same way. An ISO 8601 time is now kept as it is, and a time that is no date is left out of the graph with a warning that names the record and the field; the record stays.

- **`ws.zenodo()` checks the deposit's files before it publishes.** Nothing compared what reached the deposit with what the records point at, so a deposit could be published with a data file missing, for instance when an upload did not arrive or a run removed a file the records still linked to. After the upload, `ws.zenodo()` now lists the deposit's files. Every file it sent must be there with the md5 it was sent with, every download URL in the deposit graph under the record must name a file the deposit holds, and every distribution of a member dataset needs a download URL: a file of the deposit, or an http(s) URL elsewhere. With `publish=True` a mismatch refuses the publish before the DOI is minted and names each problem, and the draft stays recorded for the next run; a draft is kept, with a warning that lists the problems.

- **`ws.import_()` keeps only http(s) download URLs, and sends a Zenodo token only to the Zenodo API over https.** Any other download URL is left out with a warning that names the dataset. Such a dataset keeps the http(s) page the deposit gives it as its `access_url`, with the URL that was left out in its notes, and one without such a page is skipped. A URL on another host is read without the token, with a warning, and a source URL that is not http(s) is refused.

- **A Zenodo deposit reads a data file on another computer outside the workspace folder only when the workspace registered it.** `ws.add("test", ..., data=...)` registers each data file and original it makes a dataset from, `ws.convert()` each file it converts and each file it writes, and `ws.process()` each preview it writes, in `.battinfo/deposit-files.json`, so a cycler export on a lab share is still deposited, with its previews. A file on this computer outside the workspace folder is deposited as before, and a path that goes up a folder with `..` is never read. A record that names a file the deposit may not read stops `ws.zenodo()` before Zenodo is contacted, for a draft too, and the message names the dataset. `ws.preview_jsonld()` lists it as an error, and `ws.upload()`, `ws.process()` and the test-protocol artifacts leave it out with a warning. Records saved before this change that name a file on a network share outside the workspace need the `ws.add()` call that added the file to run again, which registers it.

- **One parser reads every `file:` URI.** The readers disagreed. The deposit's dropped the host of a network path, so `file://server/share/run1.csv` named `\share\run1.csv` on the current drive. Four others read `file://localhost/C:/...` as a network path to a computer called `localhost`. The artifact checks took `file:///C:/...` on Windows for a path under a folder called `C:`, so a test-protocol file in the workspace given that way was left out of the publication with a warning that it was not in the workspace. Every reader now keeps a network host, drops `localhost`, and drops the `/` in front of a drive letter.

- **A new version, a retry or a publish after a draft keeps the deposit's data files.** `ws.zenodo()` collected only the data files a dataset record named as a local `file:` path, and it pointed the records at the deposited copies, so the next run found nothing to send for them. Its file sync then removed every file of the deposit that the upload did not name, including the copies a new version takes over from the one before. A draft published with `publish=True`, a new version and a retry after a failed run all went out with `battinfo.json` and the RO-Crate but without the data. The workspace now records the local file behind each deposited copy, with its size, md5 and sha256, in `.battinfo/deposit-files.json`, by environment, Zenodo concept record and file name, and keeps the entries across versions (and when `.battinfo/zenodo.json` is deleted). A record that points at a copy finds its local file there. The file is sent again only when it changed, and when it is gone, the copy held by the record the deposit starts from (the draft it updates, or the published record a new version is made from) is kept if its md5 is the one recorded. A draft's files are recorded apart until it is published, so a draft deleted on the website leaves the entries of the published record as they were. Before anything is created or changed, the deposit asks Zenodo for the files of the record it starts from, and a copy that record does not hold refuses the deposit, naming each dataset and how to point it at its local file again. A deposit that starts a new record has no copy to keep, so such a file refuses it before anything is sent. `ZenodoClient.sync_files()` takes these copies as `keep=` and removes only files nothing points at, and a copy the deposit lacks raises a `KeptFilesError`, a `ZenodoError` that names each file, before anything on the deposit changes. `upload_files()` refuses a local file that is not there instead of skipping it. A URL under a record of the workspace's own Zenodo record counts as a deposit file without an entry too, so records pointed at Zenodo by an earlier build keep their data, and each file keeps its name, and so its URL, from one version to the next. Any other Zenodo file URL on the deposit's Zenodo that the workspace cannot place, as an earlier build could leave them, is checked with Zenodo before anything is created or changed, whether or not the deposit continues a record. A draft of this Zenodo account that is not published refuses the deposit (such as the draft a failed `ws.publish(zenodo=True)` of an earlier build pointed the records at), and so does a version of the record the deposit continues. A deposit used to publish a DOI that linked to such a draft, whose files no reader can download. The refusal names each dataset and how to point it at its local file again. A published record of this account in another concept, and anyone else's Zenodo record, stay links. The example in the `ws.zenodo()` docstring now publishes its draft with `ws.zenodo(publish=True)`; it passed the draft's record id, which asks Zenodo for a new version of an unpublished draft.

- **`ws.save()` after `ws.zenodo()` keeps the deposited file URLs.** The deposit pointed only the saved dataset records at the deposited copies, so the next `ws.save()` wrote the local paths back from the datasets in memory, and `ws.submit()` refused them. The datasets in memory now get the URLs too, after a draft as after a publish, and so do the R2 URLs `ws.upload()` gives. A draft published on the Zenodo website, or by a run that stopped before it recorded the publish, is now found at the start of the next `ws.zenodo()` and `ws.submit()`: the next deposit makes a new version of it instead of failing to edit it, and `ws.submit()` records its DOI. A draft deleted on the website stops the next `ws.zenodo()` before anything is created, and the message names the way on that keeps the record's lineage: `ws.zenodo(record_id=...)` for a new version of the published record the draft was made from, which the state now records, or, when nothing of the record was published, deleting the state file to start a new record. A draft of a new version moves only the records that still name a local file: a record on the copy a published version holds keeps that working URL until the new version is published.

- **A sandbox deposit no longer leaks into production.** `.battinfo/zenodo.json` stored the sandbox flag, but nothing read it. After a dry run on the sandbox, `ws.zenodo()` on zenodo.org tried to continue the sandbox record, the records pointed at `sandbox.zenodo.org`, and `ws.submit()` put the sandbox DOI on every record it sent. Each Zenodo now has its own state file, `.battinfo/zenodo.json` for zenodo.org and `.battinfo/zenodo-sandbox.json` for the sandbox, so a dry run on the sandbox never touches the record on zenodo.org, and the next deposit there continues that record with nothing deleted. A sandbox record an earlier build kept in `zenodo.json` is read as the sandbox's, and moves to `zenodo-sandbox.json` before a record on zenodo.org is first written. A sandbox deposit leaves the records as they are, and its DOI is never recorded on them (see Changed). `ws.publish(zenodo=True, sandbox=True)` is refused before anything is saved, unless R2 storage is configured or `allow_local_files=True`, since the registry would refuse the local files the records keep. A deposit on zenodo.org refuses a record that points at a sandbox file the workspace has no local copy of. The state files and `.battinfo/deposit-files.json` are written atomically, and one that cannot be read stops the run, naming the file, and is left as it is.

- **A Zenodo deposit archives data files hosted on R2 only when asked to.** `ws.upload()` points the dataset records at their copies in R2 storage, after which `ws.zenodo()` found no local file to deposit, so `ws.publish(zenodo=True)` with R2 configured minted a DOI for a deposit without data. `ws.zenodo()` and `ws.publish(zenodo=True)` now refuse a deposit whose records point at files on R2 before anything is sent, and the message names the files and `archive_hosted_files=True`. With R2 configured, `ws.publish(zenodo=True)` puts the files on R2 first, so it is refused the same way, before it uploads anything. With `archive_hosted_files=True` the deposit archives each file from the local file `ws.upload()` now records in `.battinfo/deposit-files.json`, and the records keep the R2 URLs. A warning names each file from the private bucket (`ws.upload(public=False)`), since the deposit makes it public. Records an earlier build pointed at R2 have no such entry: a deposit refuses them before anything is sent, naming each dataset and how to point it at its local file again, instead of publishing a DOI that only links to R2. An `s3:` URL with no such entry, which no reader can open, is refused the same way.

- **A Zenodo deposit states the checksum of the file it holds.** A dataset record takes the sha256 of its data file when the file is added, and the deposit graph and the rewritten records kept that value. A file that changed afterwards, between `ws.add()` and the first deposit or between two versions, was uploaded as it was, while `battinfo.json`, the dataset record and the registry submission still stated the old sha256 and size, and the check before the publish compared md5 only. The deposit graph now takes each deposited file's sha256 and byte size from the file as the deposit read it, as the RO-Crate already did. The dataset records get the same sha256, and the same size where they state one, when they are pointed at the deposit, and so do the datasets in memory. The check before the publish refuses a distribution that states another sha256 or size for a file the deposit holds.

- **The CLI batch path uploads only to the Zenodo sandbox, and its package names no local folder.** `battinfo batch package` and `battinfo push` wrote the absolute `file:` URL of each cell's folder, with the user name in it, into the cell, test and dataset records of `battinfo.bundle.json`, and `battinfo batch upload` and `battinfo push` deposited that file as it was. A package now holds no local path: each dataset points at the Zenodo record, which the upload fills in, and the cell, test and dataset IRIs stay as they were. `upload_zenodo_package()`, which both upload commands use, refuses zenodo.org before it sends anything, and both commands stop before they touch a file: in this release the batch path uploads only to the sandbox (`--sandbox`, or `sandbox=True` in Python). Uploads to zenodo.org from the batch path come in a later release; to publish there now, use `ws.zenodo()`. Both commands send a sandbox token: `--token`, else `ZENODO_SANDBOX_TOKEN`, else `zenodo_sandbox_token` in `~/.battinfo/config.yaml` (`battinfo config set zenodo_sandbox_token`), and `upload_zenodo_package()` without `token=` falls back to the same variable and config value, so a zenodo.org token is never sent to the sandbox.

- **A Zenodo deposit describes the registry-only records its tests point at.** Since a cell found only in the registry counts as resolved, a test or dataset on it saves, but `ws.preview_jsonld()` and `ws.zenodo()` built the deposit graph from the workspace's own records alone. The graph had no node for the cell, so publication validation failed with `publication.reference_missing_node` (199 errors for the Empa relink, under the publisher and strict policies), the tests lost the cell part of their names (199 tests shared 15 names), and `ws.zenodo(publish=True)` created and uploaded a draft before it refused. The deposit now reads the copies the workspace keeps under `.battinfo/references/`: a cell or test spec that a test or dataset points at and the deposit does not carry gets a "defined elsewhere" stub, the kind of node an external target of a parameter set already gets, with its IRI, type, name and `rdfs:isDefinedBy`, and test and dataset names take the cell's name from the copy. Nothing else is read from a copy, no copy is uploaded, and `ws.import_()` skips a cell stub instead of reporting a cell without a spec. It skips the tests and datasets on such a cell too, as before, but now says so: the counts it returns are the records it imported (they used to count every test in the graph), and `skipped` lists each test and dataset left out with its cell and the reason. A reference with no copy (looked up offline, or never looked up) is still an error, and the preview and the refusal now say that the record was not found locally and how to fetch it.

  `ws.zenodo(publish=True)` also runs its checks before it contacts Zenodo, so a publish refused for a graph error or a missing data file leaves no draft behind. The graph is the one `ws.preview_jsonld()` builds, with placeholders for the record id and DOI. No check reads those two values, and the deposited graph is checked again before the DOI is minted.

- **A deposit made without a title names its catalog.** `ws.zenodo()` gave the Zenodo metadata an automatic title when none was passed, but built the deposit graph with an empty one, so the catalog node had no `schema:name`. Where pyshacl is installed the publication check refuses that, so every `ws.publish(zenodo=True)`, which passes no title, was refused. The title is now worked out once, by the rule the metadata used, and the deposit graph, the RO-Crate and the metadata all take it; `ws.preview_jsonld()` without a title shows the same one. The CLI batch path (`build_zenodo_package`, used by `battinfo push`) had the same gap: its graph took the cell spec's name, possibly empty, while the metadata took "<name> — BattINFO Reference Datasets". The staged graph and RO-Crate now take the metadata's title, and a title passed to `upload_zenodo_package` renames both before they are uploaded.

- **`ws.import_()` reads the deposits `ws.zenodo()` writes today.** The deposit graph states a file's media type as an IANA media-type IRI (`{"@id": "https://www.iana.org/assignments/media-types/text/csv"}`) and a cell's dates as typed literals, and gives each dataset its own files under the catalog. The importer expected plain strings and one dataset holding every file, so importing any deposit with a data file raised a pydantic error (`data_format Input should be a valid string`), and from an older deposit with several datasets only the tests whose file sat on the last dataset came back. Both shapes now import: the media type is read back from the IRI and an IRI that is not an IANA media type is left empty rather than guessed, dates come from the literal, each test finds its file on its own dataset, and the test kind comes from `schema:additionalType` when the deposit states it.

- **BPX cell and state claims no longer say they were fitted.** `to_parameter_set` marked every claim of a BPX file `provenance_class: "fitted"`, including the cell's capacity, cut-offs, geometry and temperatures and the initial state of charge, so the record and its JSON-LD stated something the file never says. The `cell` and `state` claims now carry no class (the field is optional, and nothing downstream needs it); the material, electrode, separator and electrolyte claims keep `default_provenance_class` (`"fitted"`, or `None` for no class). The new keyword `provenance_classes=` sets the class of a whole part by name, for example `{"cell": "measured"}` or `{"separator": None}`, and refuses a part name or class it does not know. The five packaged BPX examples are corrected the same way; their IRIs do not change, since a parameter file's IRI derives from its parameters.

- **A search by material collates only that material's claims.** `query_parameter_sets(material_kind=..., parameter=...)` returns whole records, so `collate_claims` on the result also returned a BPX file's cell, electrode and other-electrode claims; in the BPX re-check, 4 of 10 graphite `particle_radius` claims were the positive electrode's. `collate_claims` takes `material_kind=` (a kind key or alias) and `material_spec_id=`, keyword-only, and then keeps only the claims about that material: a claim batch with that target and the matching material part of a parameter file. Without them it behaves as before. Both docstrings and the parameter-set reference page show the pairing.

- **Zero transport values in a BPX file are marked as placeholders.** A BPX file may hold 0 for an ionic conductivity, a diffusivity or a transference number where the real model lives elsewhere (the Molicel P45B file keeps it in `User-defined`), and such a value was stored as an ordinary fitted claim without a word. The import still reads it as the file states it, so an export gives the file back unchanged, but a zero or negative scalar ionic or electronic conductivity, diffusivity, transference number or transport efficiency now gets no `provenance_class` (unless `provenance_classes=` names its part), the import warns with its BPX path and value, and record validation warns `semantic.parameter_transport_not_positive` on every check of a parameter set that holds one, claim batches included.

- **BPX parameter units resolve to EMMO units.** The curated unit map had no entry for the SI units BPX states its parameters in, so most claim quantities emitted their unit as `schema:unitText`. Version 0.5.2 of the map adds `m2`, `m3`, `mol/m3`, `m2/s`, `J/mol`, `V/K`, `S/m`, `1/m`, `mol.m-2.s-1`, `J/(kg.K)`, `W/(m.K)` and `W/(m2.K)`, mapped to their EMMO 1.0.2 unit classes, and a curve claim's node carries its y unit as `schema:unitCode` next to the text. The Schmitt and Molicel P45B files now import with no unit left as free text. The unit names are added to the records context v1 and the EMMO label file.

- **The JSON-LD of a BPX record says what it leaves out.** The record's `not_imported` paths and the names of its `annex` entries (the BPX `User-defined` block) did not reach the graph, so a linked-data reader could not tell that some values exist only in the source file or the record file. Both now ride the record node as `schema:additionalProperty` values named `not_imported` and `annex`, with existing schema.org terms only. The `not_imported` note points at the source file under `schema:distribution` only when the record carries one.

- **`to_bpx` names the fields a parameter-file export lacks.** `missing_required` listed only Cell keys, so an export with a missing electrode parameterisation reported `[]`. With the `bpx` package installed, every field and block the official parser reports missing is added. The list now has one format for both exports: `"<block>.<field>"` for a field, Cell fields included (`"Cell.Electrode area [m2]"`, where it used to say `"Electrode area [m2]"`), and `"<block>"` for a block missing whole.

- **Smaller BPX fixes.** A source, runnable or mirror URL on GitHub or GitLab that names a branch or tag instead of a commit gets a warning (`semantic.parameter_file_content_url_unpinned`); an explicit `refs/heads/` or `refs/tags/` ref counts as a branch or tag even when it looks like a commit hash. A runnable copy whose parameters equal the source's (the source is already in the v1 layout) gets a warning even when the source carries no `bpx_parse` check. `check_bpx` no longer writes a doubled period after the parser warnings. A misspelt keyword to `to_parameter_set` raises a `TypeError` that names it with a did-you-mean and lists the accepted keywords, instead of naming a private function.

- **BPX docs and docstrings.** The how-to [Publish a BPX parameter file](docs/howto/publish-a-bpx-parameter-file.md) shows the code for a cell that is not in the genome yet: write an identity-only cell-spec draft, `ws.load` it and `ws.save()` it, since a draft has no IRI until it is saved. The `from_bpx` docstring no longer points at `ws.cell_spec(...)`, which the workspace does not have, and says what `extra_warnings` does. The `battinfo.interop` docstrings are plain ASCII, so `pydoc.render_doc(battinfo.interop)` works on a cp1252 console. The Python API page now covers `battinfo.interop`.

- **The A123 ANR26650M1-B flagship record says what its data sheet says.** It stored the 2.5 A standard charge as `maximum_continuous_charging_current` and the 10 A, 12-minute fast charge to 80% SOC as `pulse_charging_current`, so its JSON-LD claimed a 2.5 A maximum continuous charging current and a 10 A maximum pulse charging current, neither of which the data sheet states. Checked against the A123 data sheet (revision MD100113-02, 2012), the standard charge is now `nominal_continuous_charging_current` with a `charging_voltage` of 3.6 V, the fast charge is a note, the operating range is `operating_temperature_min` and `operating_temperature_max` instead of a discharge range, the 1 kHz impedance is `ac_internal_resistance`, and the record adds the 120 A, 10-second `maximum_pulse_discharging_current`. The IEC code and the country of origin, which the data sheet does not give, are removed. The IRI (`spec/pge5-wer6-2q82-v9k0`) is unchanged. The cell-spec snippet on the cells reference page and on battinfo.org no longer says that dereferencing that IRI returns the snippet's record.

- **The research and library copies of the A123 record no longer carry invented internals.** Both listed Al2O3 coating particles as a positive-electrode additive and gave the 15 µm aluminium foil an areal mass of 40.5 mg/cm², ten times what such a foil weighs. Their properties now match the flagship's. The packaged library record keeps only data-sheet values and has a name. The research example keeps its electrode, electrolyte and separator blocks to show the descriptor structure, and says that they are illustrative and were not measured on this cell. `CellSpec.from_library_record` and `to_library_record` now read and write a library record's `name`, which they dropped before.

- **The packaged Energizer CR2032 library record holds what Energizer's datasheet says.** It is the cell spec in the help of `battinfo batch init` and `battinfo push`, and `battinfo.publication.DEFAULT_CR2032_LIBRARY_SPEC` points at it, yet its datasheet link was on example.org and its chemistry was the superseded `Li-primary`. It now states `li-mno2` and `rechargeable: false`, links Energizer's datasheet (form no. 2032NA0618, the file whose SHA-256 the record already carried) and holds that datasheet's values: 3.0 V, a typical capacity of 235 mAh to 2.0 V on a 15 kΩ load at 21 °C, 3.0 g, 1.0 cm³, 198 Wh/kg, 653 Wh/L, -30 to 60 °C, and 20.0 by 3.2 mm. Its IRI is unchanged. `CellSpec.from_library_record` and `to_library_record` now keep `rechargeable`, and a canonical cell spec saved to the library keeps its name and `rechargeable`. The packaged library's README no longer calls it a cell-type library.

- **Every packaged example passes strict validation, and a test checks it.** `tests/test_shipped_examples.py` validates the records in `examples/`, their packaged copy and the packaged cell-spec library under the strict policy, with links resolved. Three records failed it. The coin and cylindrical research examples gave size codes without the IEC `R` prefix and now say `R2032` and `R18650`. The NMC811 powder XRD dataset named nothing it was about; it now names the material lot it measured and that lot's material spec.

- **The example cells' voltages, protocols, separators and sources fit the cells.** The LNMO, NMC811, LMFP and NMC622 coin cells, all with graphite negatives, gave their positive material's potential against lithium as the cell's nominal voltage (4.7, 3.8, 3.8 and 3.7 V). They now state 4.6, 3.65, 3.7 and 3.6 V, and every material-spec average voltage names its Li/Li+ reference. The LFP coin cell's baseline cycling test ran a protocol that charges to 4.2 V; it now runs a new LFP protocol that stops at 3.65 V. The alkaline Zn-MnO2 coin cell linked the polypropylene Celgard 2400, which does not wet with aqueous KOH, and now links a cellulose separator. The eight design-tool cells named Empa as their maker and a datasheet as their source; they now name "Example Lab" and a manual source, and say they are illustrative. The single-layer research coin cell states 4 mAh instead of 40 mAh, and the NCR18650B snippets in the README, QUICKSTART, the install smoke test and tutorial 01 use its rated 3.2 Ah instead of 3.4 Ah. No IRI changed.

- **`battinfo dataset process` converts data files to BDF again.** `convert_raw_to_bdf` and `process_timeseries_csv` passed `index=False` to batterydf's save, which batterydf 0.2 hands to the polars writer, and polars rejects it. The error was swallowed, so the command wrote no `.bdf.parquet` and inferred no test types from the data, and `process_timeseries_csv` wrote no `.bdf.csv`. Both now save the way `ws.convert()` does, with BDF machine column names, and the weekly newest-batterydf job runs their tests.

- **`battinfo dataset process --json` says why it failed.** When processing raised an error, such as a cell spec that no library holds, the JSON said `"ok": false` with an empty `errors` list, and the message went only to the console that `--json` silences. The message is now in `errors`, for a single cell folder and for each cell of a batch.

- **The records reference says where `voltage_reference` goes in JSON-LD.** The Fields introduction on every records page said the key becomes a `hasMetrologicalReference` datum, and the test-protocol notes said the same of a test condition. The emitters put it under `schema:valueReference`, since the unit already fills EMMO's one metrological reference. The introduction also says now that conditions on a declared value become `schema:valueReference` qualifiers, and that only conditions on a measured value ride an `isOutputOf` measurement node.

- **The validation contract lists `jsonld.parse_error`.** Its issue codes named `publication.jsonld_parse_error`, which nothing emits. A test now checks that every code the list names is one the validator emits.

- **The contribution template's example cell-spec IRI names a real cell spec.** The `battinfo.yaml` that `battinfo dataset init` writes gave an IRI under `cell/`, the namespace of cell instances, that named no record. It now gives the packaged Energizer CR2032 cell spec, `spec/7r2m-4q8v-k6nt-c3pj`, which `battinfo dataset process` finds in the packaged library.

- **The extended research example no longer carries invented A123 values.** `examples/cell-spec/research/extended.example.json` describes the A123 ANR26650M1-B, but it kept an alumina additive, a 40.5 mg/cm² aluminium foil, an etched collector, 2000 cycles and a 5-8 milliohm impedance. Its properties now match the data-sheet flagship, the additive and the foil mass are gone, and its electrode, electrolyte and separator blocks say they are illustrative. The library copy of the cell now gives its negative electrode as unknown, as the flagship and the data sheet do, and the research copies say that their graphite basis belongs to their illustrative internals. In both research copies the coating loading, thickness, porosity and compaction density now agree.

- **Example component specs no longer claim a datasheet they do not name.** 37 material, electrode, electrolyte, separator, housing and current-collector examples gave `datasheet` as their source without saying which one. Their values are typical figures, so they now have a `manual` source and a note that says they are illustrative. A test checks that every example with a datasheet source names it. The nine material specs that called their specific capacity `Measured` now state it as a nominal value with its conditions, so their JSON-LD no longer describes a measurement that did not happen.

- **`battinfo workspace init` scaffolds the CR2032 that the library describes.** The scaffold wrote the Energizer CR2032 as `Li-primary`, citing a datasheet file that was not there. It now writes `li-mno2`, `rechargeable: false` and the URL of Energizer's datasheet, and workspace cell specs keep `rechargeable`.

- **A malformed `battinfo.yaml` gives an error, not a traceback.** A YAML syntax error, or a manifest that holds a list instead of key: value pairs, stopped `battinfo dataset process` with a Python traceback and no JSON. The manifest loader now raises a `ValueError` that names the file, so `--json` reports it in that cell's `errors`.

- **Material datasets pass the dataset subject check in their own right.** The rule that a dataset must be about a cell accepted any `spec/` IRI, so a powder XRD dataset passed only because material specs share that namespace. The rule now accepts material lots (`material/`) as well, and its message names cells, materials and specs.

- **The JSON Schemas say where `voltage_reference` goes in JSON-LD.** The `conditions` description said the key emits as `hasMetrologicalReference`, but the emitters put it under `schema:valueReference`, as the records reference already says. The description, its packaged copies and the web copy now agree with the emitters.

- **The entry pages and how-tos match a real run.** The getting-started CLI quick reference now works after an install: it validates the cell spec the page just published, says that `battinfo template cell-instance` writes `draft.json`, saves the cell where its spec is, and shows where the packaged examples are. Its CR2032 example, and the one in the Python API page, use `li-mno2` instead of the superseded `Li-primary`, and its Validation card links to the validation contract. QUICKSTART step 3 says what the resolver document holds (the cell's EMMO types and its `hasProperty` nodes are on the `isDescriptionFor` node), and step 4 shows the output of a real run on a core install. The README, the reading-a-record page and the docs index name `hasNumberValue`, the predicate the JSON-LD uses, instead of `hasNumericalValue`. The README describes `battinfo push` as the Zenodo batch path it is and moves the verification gate to Contributing, since it needs a checkout. The collection how-to no longer claims that the registry's served RDF carries the membership edges; workspace-authoring no longer says test-spec templates fail `ws.load()`. Reading registry data now covers the sign of the current, where cycle numbering starts, capacity columns that do not follow the BDF definitions and how to count charge instead, what `links()` returns and what `nominal_capacity_source` holds.

- **`ws.convert()` does not call a row counter data loss.** Converting the tutorial's own Neware sample printed a DATA-LOSS WARNING for `Record`, a column that only numbers the rows (1, 2, 3, ...). In a file of at least 10 rows, a source column left out of the BDF file whose values are 0, 1, 2, ... or 1, 2, 3, ..., one per converted row, is now reported as a row counter the row order already holds, and is not recorded as lost in `.battinfo/conversions.json`. A column with any other values, or any column of a shorter file (where a single 1 or a 0/1 flag looks like a counter by chance), is still reported as data loss.

- **Help text, messages and docstrings say what the package does.** The batch path still said cell type where it means cell spec: in `battinfo push --help` and `battinfo batch init --help`, the `battinfo query cell-spec` and `battinfo publish` help and output, and the errors for a `--cell-spec` value that matches no spec or several. Saving a cell whose spec was not in the source root said "Register the type first". All of them now say cell spec, and the `--cell-spec` help says it takes the spec's IRI as well as its manufacturer and model. An unknown keyword to `ws.add(...)` used to fail deep inside: as Python's `TypeError` naming a private method (test, cell, equipment), as a pydantic error (material and electrode records), or as a complaint about a missing `name=` (`ws.add("parameter_set", reocrd=...)`). Every record type now refuses it up front, naming `ws.add`, suggesting the closest keyword and listing the accepted ones, and `help(ws.add)` lists the keywords a test takes, `protocol=`, `description=`, `status=` and `license=` among them. The `ws.zenodo()` docstring gave `battinfo-reference` as the default community; the default is `battery-knowledge-base`. `battinfo.save_dataset` documents `mode`, `duplicate_policy`, `resolve_references` and what it returns for each status, and `validate_record_report`, `validate_publication_report`, `TestSpec`, `Test` and `Dataset` have docstrings.

- **Renaming a cell with a serial number keeps its IRI.** A cell's IRI was seeded from its name when it had one, so a new display name minted a new cell, and every test and dataset seeded from that cell moved with it. The seed now takes the serial first, then the name, then the batch, as the `ws.add("cell")` documentation already stated. `create_cell_instance()` ignored the name while `ws.add("cell")` and `save_cell_instance()` used it, so one physical cell could get two IRIs depending on which function created it; all three now agree. Cells without a serial keep their IRIs. A cell that has both a name and a different serial gets a new IRI compared with earlier development versions; to keep a published one, pin it with `ws.add("cell", ..., iris=[...])`.

- **`ws.submit()` sends a cell spec's own title.** Every cell-spec submission was titled "<manufacturer> <model>", so a cell spec retitled with `battinfo.naming` ("Flores 2026 graphite AQ-1 cell spec") kept its old title in the registry. The record's `name` now wins; manufacturer and model are the fallback.

- **A property without an EMMO class no longer gets an invented one.** When a property or parameter key had no mapping, the JSON-LD emitter generated a class name such as `battinfo:solidDiffusivity`, declared nowhere, so the IRI resolved to nothing. Such a quantity node now carries only its value-basis class (`ConventionalProperty`, `MeasuredProperty`, ...) with the record key as `skos:prefLabel`, and validation warns `semantic.property_unmapped`, now for parameter-set claims as well. Five keys that hit the old fallback in the examples map to published classes: `particle_d50` to `D50ParticleSize`, `compaction_density` to `CalenderedDensity`, `initial_concentration` to `InitialChargeCarrierConcentrationInElectrolyte`, `solid_diffusivity` to `GuestDiffusivity`, and `entropic_coefficient` to `TemperatureCoefficientOfTheOpenCircuitPotential`; `transport_efficiency` types as `TransportEfficiency`. The last three are classes from domain-electrochemistry 0.39.0 (see the EMMO pins entry). The records context gains the three new class terms (append-only, 647 to 650), and `scripts/gen_battinfo_vocab.py` now fails if code generates a `battinfo:` name. IDENTIFIER_POLICY.md section 14 is amended to describe this.

- **Dataset IRIs no longer depend on where the workspace folder sits.** A dataset's identity seed included its access URL, which for a local data file is the absolute `file:///` URI, so the same workspace built in another folder (by a colleague, by a CI job, or after moving the project) minted new dataset IRIs, and publishing again created duplicates of the same data. The seed now takes a locator that does not depend on the folder: an explicit https access or download URL as before, otherwise the data file's path relative to the workspace root in POSIX form, otherwise its folder and file name (`run1/data.csv`), so two files of one name in different folders outside the workspace stay two datasets. A relative path is read against the workspace root, not the current directory, so a notebook in a subfolder mints the same IRIs. `ws.add("test", data=...)` and `save_dataset()` into a workspace's records folder use one shared helper, `battinfo.entities.dataset_locator_seed()`, and so does the re-mint that keeps two colliding records of one workspace apart, which used to hash the absolute path. The older publication-package path, `publish_publication_package()` and `Workspace.build_publication_package()`, seeded on the dataset folder's absolute URI; it now uses the same helper, with the dataset folder and its parent (`project/run-1`) as the location when there is no remote URL, and the same seed as the other two (cell, test, location, name), so a dataset with a remote access URL gets one IRI whichever of them mints it. The record's local `access_url` is unchanged. Datasets authored from local files therefore mint different IRIs than in earlier development versions; to keep one that is already published, pin it with `ws.add("test", ..., dataset_iris=[...])`.

- **Registry submission refuses local file paths.** Publishing a workspace to the registry sent each dataset's local `file:///C:/Users/<name>/...` paths as its access and download URLs, so the registry published the submitter's user name and folder layout as the only links, and nobody else could follow them. `ws.submit()`, the registry half of `ws.publish()`, `battinfo.api.submit_publication_package()` and the paths built on it (`publish_ingest_workspace()`, `run_demo_pipeline()`, `publish()` to a registry) now refuse any record whose `access_url`, `content_url`, `download_url`, `provenance.source_url` or `record_url` is a `file:` URI or a local path, or whose `source_file` or artifact `locator` is an absolute path or a `file:` URI (a file name or a relative path there is fine). The protocol importers behind `battinfo import-protocol` stored the absolute path of the imported file in both; they now store it relative to the current directory, or by its name when it lies outside it. The error lists each record and field and says what to do: deposit the files first, for example with `ws.zenodo()`, so the records carry https URLs. `ws.submit()` checks every record before it sends anything, and with `allow_partial=True` it sends the others and reports the refused ones. `allow_local_files=True` (`--allow-local-files` on `battinfo demo verify` and `battinfo ingest publish`) lifts the check for a local test registry. `ws.zenodo()` and `ws.upload()` now also point a dataset's local `provenance.source_url` at the deposited copy of its file, so a deposited workspace passes. The ingest builder behind `battinfo ingest publish` no longer writes the ingest folder or a file path into any URL field: the cell names its folder in its notes, each test names its file in `source_file` and gets the uploaded artifact's URL as `source_url` when there is one, and each file a dataset's record names follows its own uploaded copy, so a publish with an artifact base URL or an uploader passes without the override. (Every upload used to rewrite the record's first file, so a dataset of several files kept local paths for the others.) The deposit preview is unchanged. Known limitation: a Zenodo deposit of more than 90 data files is zipped by test kind, and the registry cannot yet point a record at a file inside an archive, so those records keep their local paths. `ws.publish(zenodo=True)` without R2 storage therefore refuses such a workspace before it deposits anything, instead of failing at the registry half after the DOI exists; publish it to Zenodo alone with `ws.zenodo(publish=True)`, or split it into workspaces of at most 90 data files.

- **`ws.add("test", data=...)` refuses a data file that does not exist.** Run in a folder without the file, the getting-started workspace snippet saved a dataset record for `bdf/S1.bdf.csv` with no error; only the deposit preview objected later, with a message about URLs that sent the reader after the wrong problem. A missing `data=` or `raw=` file, or a missing entry in a `datasets=[...]` list, now raises `FileNotFoundError` naming the path it resolved to, before any record is created. The `ws.add()` and `ws.load()` docstrings now say that a relative path resolves against the workspace root, not the current directory.

- **`ws.load()` no longer drops draft keys it does not read.** The MN2400 cell-spec draft supplied for the evaluation kept its five datasheet values under `specs`, the key drafts used until June, and `ws.load()` loaded none of them; a test-spec draft lost its `termination_criteria` cutoff the same way, and so did typos and unknown keys, while both records passed strict validation. Cell-spec drafts now read `specs` as an alias of `properties`, merged the way `CellSpec(specs=...)` merges it. A draft reads every key that has a home in the record it becomes: the fields of `CellSpec` or `TestSpec` (such as `datasheet_revision`, `product_type`, the electrode, electrolyte, separator and housing structure and their `*_spec_id` links, `version`, `protocol_url`, `comment`, and an `id` or `uid` that pins the IRI), the arguments of `create_equipment_spec()` for an equipment spec, the flat provenance keys (`source_url`, `retrieved_at`, `curated_by` and the rest) and the spellings the model constructors also take (`model_name`, `notes`, `test_kind`, a flat property name). So the drafts that `battinfo template cell-spec-draft` and `template_test_spec_draft()` write load with their `comment`, `datasheet_revision`, `version` and `protocol_url`. A test-spec draft's `protocol` name, which the test-spec record has no field for, is kept in its notes like `instrument` and `atmosphere`. Only a key with no home raises a `ValueError` that names the file and the key, with a did-you-mean and the keys that draft type accepts; keys starting with `_` stay comments, and a value given two ways that disagree (`model` and `model_name`, `source_url` and `source.url`) raises too. A test-spec draft's `termination_criteria` raises with the current way to state a cutoff: in the step that ends at it (`"Discharge at C/5 until 0.9 V"`) or as a structured `termination` on a `method` step. A property given as a range or as text (`min_value`, `max_value`, `typical_value`, `value_text`) is no longer dropped along with the unfilled template placeholders, and a property value that is not a quantity object, such as a bare `1.5`, raises instead of being dropped.

- **Templates no longer write a placeholder IRI.** `battinfo template cell-instance` carried `"id": "https://w3id.org/battinfo/cell/0000-0000-0000-0000"`, which `battinfo save cell-instance` saved as a real record and every validation policy accepted, so everyone who followed the getting-started steps claimed the same IRI. The other templates did the same for their record types. No template, on the command line or in Python, now writes an `id`, `short_id` or derived `identifier` unless `--uid` or `uid=` is given, and a linked IRI that was not given (`--cell-spec-id`, `--cell-id`, `--related-cell-id`, a component's spec) is left out rather than pointing at an all-zero record. Saving the filled-in record mints its IRI from its natural key, the way the matching builder (`CellSpec`, `TestSpec`, `create_material_spec()`, `create_organization()`, `create_channel()` and the rest) mints it from the same fields; `save_record()`, the `save_*` functions, `battinfo save` and `save_library_cell_spec()` all do this. A saved dataset template gets the IRI the builder gives the template's inputs, since the cells and tests it lists are related ones and stay out of the seed. A record with no natural key to mint from is refused, with an error that says to give it a uid: a component such as a separator, an equipment record, or a cell with no serial number, batch or name. A random IRI there would turn every re-run of the save into a duplicate record. Validation still rejects any record whose own IRI has the all-zero uid `0000-0000-0000-0000`, under every policy, with an `identity.placeholder_iri` error that says it is a template placeholder, so a draft made from an older template cannot be saved by mistake; `save_library_cell_spec()` refuses one too.

- **A new version of a published dataset saves under the strict policy.** A dataset with `published_at` and no `created_at`, which is what `Dataset.from_record()` gives for a published record, got `created_at` set to the time of saving. That is after the publication date, so strict validation refused the save with an error about `published_at`, a field the user never touched, and every new version of such a dataset failed this way. `save_dataset()` and the workspace engine now default `created_at` to `published_at` in that case; without either date it is still the save time. Such a save is a modification of the published dataset, so its `modified_at`, when not given, is the save time; falling back to `created_at` would report the old publication time as the new version's last change. The validator's rule that `published_at` is not earlier than `created_at` is unchanged.

- **`ws.save()` reports the records that failed validation.** A record the save-time index rejected, such as a test whose cell or protocol IRI does not resolve, was listed as `[created]`, and the save ended with "Next: ... ws.publish() to publish"; the error was only in the returned dict under `index.failures`. Such a record is now listed as `[failed]` with its error, even past the first ten of its kind, and its item in the returned summary carries `failed` and `error`. The closing line counts the failures and says to fix them and run `ws.save()` again before publishing.

- **A published record referenced by IRI or search hit counts as resolved.** `help(ws.add)` says a cell given by IRI is resolved in the registry, but the workspace never asked: a test added with `cell="https://w3id.org/battinfo/cell/..."`, or on a cell brought in with `ws.load(<search hit>)`, failed the strict save-time reference check with "Referenced cell not found in source_root", and `save_dataset()` refused a dataset about that cell the same way. With a registry configured the workspace now looks such a record up and keeps a read-only copy of the published canonical record under `.battinfo/references/<kind>/`. Reference validation against a workspace's `.battinfo/records` folder also reads that folder, and `ws.submit()` never sends the copies. This covers cells referenced by IRI, serial or search hit, cell specs from `ws.search()` hits, and test specs given to `ws.add("test", spec=...)` by IRI. Each record is looked up at most once per session, with a 10 second timeout: a failed lookup is remembered rather than repeated by every `ws.add()` that references the record, and a cell already found by its serial number is reused when it is referenced by IRI. With `registry_url=None` an unresolved reference stays an error, and `ws.save()` says it could not be checked offline.

- **A cell-spec draft keeps its title.** `ws.load()` of a cell-spec draft copied its `handle` but ignored its `name`, so the record was always titled "<manufacturer> <model>" and a build that set titles from `battinfo.naming` lost them silently. The draft's `name` now wins; without one the default is unchanged, and the IRI never depends on it.

- **BattINFO is cited by its existing Zenodo concept DOI.** The README carried a placeholder badge and said 0.8 would be the first archived release, but releases have been archived on Zenodo since v0.2.0 under the concept DOI 10.5281/zenodo.6304782. The README badge and citation, `CITATION.cff` and battinfo.org now use it, and RELEASING.md says how a published GitHub Release reaches Zenodo. battinfo.org also showed outdated ontology pins (domain-battery 0.18.7, domain-electrochemistry 0.33.0); it now shows the pinned 0.20.2 and 0.37.2, and a test keeps the two in step with `battinfo.ttl`.

- **The registry reader checks MD5 checksums, not only SHA-256.** `Registry.download()` and `Registry.read()` checked a file only when its record stated a SHA-256. Files whose record states MD5, the checksum Zenodo provides (all 95 Flores half-cell datasets among them), were downloaded and read with no check and no warning, and a cached file replaced by another dataset's file was read back as if it were the right one. The reader now checks any algorithm Python's `hashlib` provides and fetches a cached copy again when it no longer matches, as it already did for SHA-256. A file whose record states no checksum it can check is still used, with a `UserWarning` the first time. `RegistryFile` gains `checksum_algorithm` and `checksum_value`, and the catalog gains columns of the same names. `sha256` stays, filled only for SHA-256, and a catalog cached with the old columns is rebuilt.

- **The submit journal records which registry a record went to.** `ws.submit()` skips a record whose identical payload already succeeded, but its journal kept only the record and a payload hash. A workspace rehearsed against a local registry and then pointed at production skipped every record as "already submitted" and sent nothing. Each journal entry now stores the registry's base URL, normalized (lower-case scheme and host, no default port, credentials or trailing slash), and a success counts only for the same registry. Host names are not resolved, so `localhost` and `127.0.0.1` count as two registries. Entries written before this change name no registry and match none, so their records are sent once more, which is safe because the registry deduplicates identical payloads.

- **Validation warns about a `schema_version` this release did not write.** The JSON Schema checks only the form of `schema_version`, so any value passed, 9.9.9 under `--policy strict` included. A record stamped `0.1.0` or `1.0.0`, the versions earlier releases wrote, now gets the warning `semantic.schema_version_superseded`. Any other version except the current `0.2.0` gets `semantic.schema_version_unknown`. Both are warnings under every policy, so nothing that validated before fails now. Published records stamped `1.0.0` or `0.1.0` will show the superseded warning when validated. `battinfo.bundle.SUPERSEDED_SCHEMA_VERSIONS` lists the earlier versions. Some code still wrote `1.0.0` into records it had just built, which would have drawn the warning for no reason. A cell spec built from a datasheet library file (`CellSpec.from_library_record`, behind `CellSpec.from_path`, `derive_cell_spec` and the `battinfo push` batch path) took the library file's version. The library record builders defaulted to `1.0.0`, and `from_record` used `1.0.0` for a record stating no version. All of these now write `0.2.0`. A record read back with `from_record` and saved again still keeps the version it states.

- **Writing a workspace's record folders on Windows waits out a briefly held file.** The workspace engine's `save_workspace()`, `check_workspace()` and `bundle_workspace()` replace each record folder by renaming a freshly written copy into place, and Windows refuses that rename while any file inside the folder is open. A virus scanner or search indexer opening a new file for a moment was enough to fail the write with `PermissionError: [WinError 5] Access is denied`. Each rename now retries with a short backoff for up to about two seconds, and a swap that still fails restores the original folder as before.

- **Handles keep letters such as ø and æ.** `battinfo.naming` dropped letters that Unicode does not decompose, so "Topsøe" became `topse`. They now take their usual ASCII spelling (ø to o, æ to ae, ß to ss, ł to l).

- **A BPX Validation section is named on import.** Top-level sections other than Header, Parameterisation and State were skipped without a warning, so the five measured discharge curves in the Schmitt et al. 2026 file disappeared silently, against the importer's own rule. The warning now lists every Validation series and says the curves stay in the source file; any other unknown top-level section is named too.

- **A test-spec draft keeps its explicit `id`.** `ws.load()` ignored the `"id"` of a `.test-spec.json` draft and minted a new IRI from the name, so a corrected name moved a published test spec. The draft's `"id"` (or `"uid"`) is now used and checked as a `spec/` IRI.

- **Test-spec JSON-LD keeps current densities.** Coin-cell protocols state their currents per electrode area, for example a constant-current step with `setpoints={"current_density": {"value": 0.1, "unit": "mA/cm2"}}` and a constant-voltage hold that ends at `{"quantity": "current", "value": 0.05, "unit": "mA/cm2"}`. Both JSON-LD emitters, `record_to_jsonld(record, "test-protocol")` and the deposit graph from `ws.preview_jsonld()`, dropped the setpoint and wrote the cutoff as a `TerminationQuantity` with no unit, and the gold-standard check still passed. The setpoint now emits as an `ElectricCurrentDensity` control parameter and a current cutoff stated per area as a `LowerCurrentDensityLimit` or `UpperCurrentDensityLimit`, each with its unit; a setpoint under the `current` key in an areal unit is typed the same way. The curated unit map gains `mA/cm2`, `A/cm2` and `A/m2` (EMMO 1.0.2 unit IRIs), product spellings such as `mA cm-2` resolve to them, and a setpoint or cutoff whose unit has no IRI keeps its symbol as `schema:unitText` instead of losing it. The records context gains six terms (append-only, 650 to 656).

- **`TestSpec.experiment` renders what the record says.** The property, documented as the method rendered back to PyBaMM-style strings, forced a unit on each quantity, read every duration as seconds and printed a loop as the word "group": a constant-voltage hold ending at 0.05 mA/cm2 came out as "Hold at 4.2 V until 0.05 A", a 6 h rest as "Rest for 6 seconds", and a loop around the whole method lost its repeat count. Values now render in the unit they are stated in and durations in their own unit ("Rest for 6 hours"). Every loop is unrolled, its steps repeated `count` times, which is the list `pybamm.Experiment` takes; `render_method()` still returns a single top-level loop as `(steps, cycles)`, and the new `battinfo.testmethod.render_experiment()` gives the unrolled list. A step the grammar cannot write faithfully, such as a constant-current step with no direction, renders as its description instead of a guess, a loop with no count stays one "Repeat (count not stated)" line, and numbers keep up to 12 significant digits without exponent notation.

- **Step strings take a current density, and a current cutoff's unit is checked.** `parse_step("Charge at 0.1 mA/cm2 until 2.5 V")` raised `ExperimentSyntaxError`, so a protocol stated per area could only be written as structured steps, while `ws.template("test-spec")` offers only strings. The grammar now reads a current per area (`mA/cm2`, `A/m2`, `A/cm2`, `µA/cm2`, and spellings such as `mA cm-2`) as a `current_density` setpoint normalised to mA/cm2, and `until 0.05 mA/cm2` as a `current` cutoff in mA/cm2, the form the Empa specs on the registry use; the comparison shorthand takes `"Current < 0.05 mA/cm2"` and `"Current density < 0.05"`. PyBaMM's own grammar has no current per area, so such strings are a BattINFO extension. Unit prefixes in step strings are read case-sensitively, as SI writes them (`M` mega, `k` kilo, `m` milli, `u` and `µ` micro, `n` nano): the grammar used to fold case, so `1 MA` was read as 1 mA and `1 MW` as 1 mW. `1 MA/m2` is now 100000 mA/cm2, plain currents take the same prefixes, and a prefix the grammar does not read (`KA`, `pA/cm2`, `mA/Mm2`, `1 MW`) or an upper-case prefix on a lower-case unit letter (`Ma`) raises instead of being guessed. A `current` cutoff in a unit of another quantity (`V`, `Ah`, `C`, `s`, `%`, `W`) is refused when it is authored as a string, as in `"Current < 0.05 C"`. A step built from a stored record or a dict keeps such a cutoff and raises a `UserWarning` that names the step, the unit and the quantity to use, so specs published or imported with one still load through `TestSpec.from_record`. Current units, areal units and units the check does not know (a specific current such as `mA/g`) pass silently. Current density is not added to the termination vocabulary, so the save-time schema is unchanged.

- **`pip install "battinfo[processing]"` installs the converter from PyPI.** The extra required `batterydf>=0.2`, which pip could not match while the release candidate 0.2.0rc2 was the only 0.2 build on PyPI, so the docs sent readers to a pinned batterydf commit on GitHub. The extra now requires `batterydf[nda,excel,mat]>=0.2.0,<0.3`, which batterydf 0.2.0 on PyPI meets; the docs and the converter error messages give that one line. CI had been testing the GitHub commit, 30 commits newer than the release candidate. It now tests batterydf 0.2.0 from PyPI, the install smoke job converts a file with the extra installed from the built wheel, and a weekly job runs the converter tests against the newest batterydf on PyPI.

- **The records context names the EMMO classes it should.** `records.context.v1.json`, the context every emitter uses and the file served at `https://w3id.org/battinfo/context/records/v1.json`, was frozen before domain-electrochemistry 0.37.1 and domain-battery 0.20.2 were adopted. Six properties (`power_capability`, `maximum_power`, `power_energy_ratio`, `round_trip_energy_efficiency`, `capacity_threshold_exhaustion`, `charging_time`) still expanded to private `battinfo:` terms although the curated property map gives them EMMO classes, `capacity_fade` still pointed at the CapacityFade phenomenon instead of CapacityFadeRate, and `PrismaticBattery` used an IRI the battery ontology deprecated. No release has shipped v1, so it is corrected in place. The six `battinfo:` placeholders leave the published vocabulary, documents no longer need a local PrismaticBattery patch, and a new test fails if v1 and the curated maps disagree again. After 0.8.0 a change of meaning needs a v2 context.

- **A housing spec in a format with no case class of its own converts to JSON-LD.** A housing whose `cell_format` is `other` or `unknown` types its case as the generic `Case`. The records context defines that class, but the JSON-LD validator built its allowed `@type` set from the mapping tables alone and rejected it, so `record_to_jsonld()` raised instead of returning a document. The validator now also accepts every class term of the bundled v1 records context, which puts what the emitters write and what the validator accepts on one source. Unit terms are the exception: the context also binds units such as `V`, `Ah` and `MWh`, and a unit is the value of `hasMeasurementUnit`, never a node's type, so `{"@type": "V"}` is still rejected. Which terms are units is read from the curated and candidate unit maps and from the unit symbols the context defines, a table that moved from `scripts/assemble_context.py` to `battinfo.jsonld.CONTEXT_UNIT_SYMBOLS` so the validator can use it. A bare `@type` that is defined nowhere is still rejected. The packaged-example sweep in the tests no longer skips an example whose JSON-LD fails validation, and it checks every emitted `@type` against the validator.

- **Licences are stated as working SPDX links everywhere.** The deposit graph copied a dataset record's licence into its member node as given, so `license: "cc-by-4.0"` came out as the bare string `"schema:license": "cc-by-4.0"`. The catalog node and the RO-Crate root did state an IRI, but built it from the lower-case id, and `https://spdx.org/licenses/cc-by-4.0.html` is a 404: SPDX paths are case-sensitive. The catalog, every member node and the RO-Crate root now state the licence the way `record_to_jsonld()` already did: a URL as it is, a known id as its SPDX page spelled the way SPDX spells it (`https://spdx.org/licenses/CC-BY-4.0.html`), under both `schema:license` and `dcterms:license`, and any other text as a plain literal rather than a guessed link. The table of SPDX pages now covers all 26 ids `ws.license()` accepts. Reading a publication bundle back (`load_publication()`, `LocalWorkspace.import_publication()`) accepts the IRI form and keeps the IRI as the dataset's licence; before, it failed on any member licence given as a URL. The dead links earlier versions wrote are repaired on the way through: an spdx.org page that matches a table entry apart from case, or is named by one of the table's lower-case ids (`gpl-3.0.html` becomes `GPL-3.0-only.html`), is read back from a bundle and emitted by `license_node()` in SPDX's spelling, so a record that stored `https://spdx.org/licenses/cc-by-4.0.html` now states `https://spdx.org/licenses/CC-BY-4.0.html`. An spdx.org page the table does not know is kept as given.

- **The Zenodo deposit graph reads a dataset's own `about` and understands collections.** The deposit builder took a member dataset's `schema:about` and its generated-by test only from the tests' `dataset_ids`. A corpus that links each dataset to its cell and test through the dataset's `about` list, and leaves `dataset_ids` empty, got no `schema:about` on any member, so `preview_jsonld()` reported `publication.dataset_about_missing` for every dataset and publishing was refused (95 errors on the Flores half-cell corpus). The dataset's `about` is now the primary source, unioned with what `dataset_ids` gives, and a test lists every dataset that names it as `hasOutput`/`prov:generated`. A collection (`additional_type = "DatasetSeries"`) is now typed `dcat:DatasetSeries` in the deposit and carries no empty distribution arrays, and its members carry `dcat:inSeries` and `schema:isPartOf` pointing at it, as the record and resolver emitters already did. The publication validator and its SHACL shapes exempt a series from the about and distribution rules. A `dcat:inSeries` target inside the package must be typed `dcat:DatasetSeries` (`publication.series_target_not_series`); a target outside it only warns (`publication.series_not_in_package`), since a collection may be published before its members. On the Flores corpus the gold-standard check goes from 98 errors and 96 warnings to a clean pass.

- **Pre-release fixes from the close-out review.** Three defects that would
  have frozen into 0.8.0:
  - *A collection could not be submitted.* `ws.submit()` sent
    `"distributions": []` for a dataset with no file of its own, which is
    what a `DatasetSeries` collection is, and the schema requires at least
    one entry when the key is present. The key is now left out.
  - *Two property keys emitted class names that do not exist.*
    `nominal_continuous_charging_current` and
    `nominal_continuous_discharging_current` carried candidate class IRIs
    the ontology never minted, so their `@type` resolved against the
    document base. They now emit the published `ChargingCurrent` and
    `DischargingCurrent` (context 645 to 647 terms, append-only). Both
    keys are now in the curated map, and their schema slots and v1 terms
    name the same two classes, corrected in place before the release.
  - *The graph-equivalence sweep skipped subfolders*, which is where that
    record lives. It is now recursive, checks that every kind and every
    file is reached, and a new test fails on any class or predicate that
    falls back to the document base.

- **`ws.convert()` works against batterydf 0.2, the version the
  `processing` extra requires.** CI had been testing against a July
  snapshot that predates 0.2, and three things had drifted. The reader
  plugin name moved from `meta["source"]` to `meta.bdf.source`, so the
  unmapped-column report (the DATA-LOSS WARNING) silently stopped
  printing while columns were still being dropped. `bdf.io.save` no
  longer converts labels by default, so converted files came out with
  human-readable headers (`Voltage / V`) where every earlier file has
  machine names (`voltage_volt`); convert now asks for machine names.
  And the NEWARE binary, Excel and MATLAB readers became optional in
  batterydf, so `pip install battinfo[processing]` could no longer
  convert the `.ndax`, `.xlsx` and `.mat` files that `ws.convert()`
  auto-detects; the extra is now `batterydf[nda,excel,mat]`. A source
  with no mappable test-time column now fails with a named error and
  writes nothing (previously a BDF file with no time axis). The CI pin
  moves to batterydf 0.2.0, and
  `ws.bdf_columns()` lists `step_id` in place of `step_index`, which is
  no longer a BDF term.

- **Release-review fixes (independent 0.8.0 pre-release review, F1-F6 +
  onboarding).** An external review of the release candidate reproduced
  real defects; all confirmed items are fixed with regression tests:
  - *Release workflow (F1):* the CI workflow's distribution artifact is
    renamed `ci-dist` — release.yml runs CI as its gate and then uploads
    its own `dist` in the same run, and the duplicate name would have
    failed every release run at the second upload.
  - *BPX temperature masking (F2):* `to_bpx` no longer overwrites an
    imported `Reference temperature [K]` with the 298.15 K convention.
    The new default `"auto"` keeps the value carried by cell extras and
    applies the convention only when nothing provides the field; an
    explicit float still forces, `None` still omits.
  - *BPX v1 State import (F3):* a top-level `State` block is read, not
    discarded: `from_bpx` folds the initial and ambient temperatures into
    its Cell extras, and `from_bpx_parameters` reads the block as the
    record's `state` part, so v1 → record → v1 round-trips with state
    values intact. Unrecognized State entries are skipped by NAME, never
    silently.
  - *Inline JSON-LD context (F4):* inline emission now embeds the
    versioned hosted context (`records.context.v1.json`) instead of the
    stale flat assembled context, which had missing equipment terms
    (Description, BatteryCycler, ...), the deprecated hyphen-named
    PrismaticBattery IRI, retired power-key IRIs, and the pre-0.37.1
    CapacityFade class.
    Inline and URL modes now expand identically by construction. A new
    corpus-wide sweep asserts every emitted bare `@type` resolves in the
    context — it caught five more unresolved classes (Manufacturing,
    Negative/PositiveElectrode, MolarMass, SpecificSurfaceArea), now
    appended to the context.
  - *Reference validation (F6):* strict reference checking now validates
    `reference_electrode_spec_id` (cell specs) and `equipment_id` /
    `channel_id` (tests) against their expected record kinds — missing
    hardware links used to pass silently.
  - *Onboarding (F8, F7 docs):* the Quickstart validates the record the
    reader just created instead of a repository checkout file, states the
    full emitted `@type` stack, and the getting-started CLI examples use
    `--include-packaged-examples` so they work outside a checkout.
  - *Small fixes:* the BDC export docstring now states it is a partial
    inverse (measurement-availability flags are not reconstituted, F9);
    the docs navbar no longer loses the version/theme switchers to a
    duplicated `navbar_end` key (F11); the Neware tutorial sample's
    DateTime column agrees with its elapsed-time axis (F15).

- **A deposit that zips its files leaves no record on a file URL it does not hold.** After a deposit that held each file as itself, a later one with `bundle="single"`, or one zipped by test kind, left the dataset records on URLs of files the record no longer held, or on the previous version's URLs and checksums, and `ws.submit()` sent them with the new DOI. `ws.zenodo()` now points such a record back at its local file, with the checksum and size of the file as deposited, and says how many it moved, so `ws.submit()` refuses it as after any zipped deposit.
- **The release checklist's Zenodo sandbox run and the dataset-collection how-to deposit again.** Both open their workspace with `registry_url=None`, where a deposit has refused since it began asking the registry about each new IRI (#483), so `scripts/zenodo_sandbox_check.py` stopped at its first step. The script and the how-to now pass `allow_unchecked_iris=True`, the script answers the lookup of its `ws.submit()` step itself and drops `BATTINFO_REGISTRY_URL` from its environment, and a test runs its six steps against a sandbox answered in memory.
- **A workspace folder that was renamed or moved finds its data files in the next version.** `.battinfo/deposit-files.json` named each deposited file by its absolute path, so after a rename, or on another computer, every file counted as deleted and a new version kept the previous version's copies, a changed file included, without a word. A file in the workspace folder is now also listed by its path inside the folder (`path_in_workspace`), which is read against the folder as it is now, and an index with absolute paths alone still reads. A deposit that keeps a copy because it found no local file prints a line that names the file and the path it looked for.
- **A dataset keeps the time it was first published, and a draft published on the Zenodo website gets one.** A `Dataset` saved again without a `published_at`, as when an authoring script runs in a new session, keeps the one its saved record holds instead of losing it and taking the next version's; one equal to the saved `created_at`, which 0.8.0 wrote at every save, is still dropped. When `ws.submit()` or `ws.zenodo()` finds a recorded draft published on zenodo.org, the datasets it holds get their `published_at` (midnight UTC of the publication date Zenodo reports when that is an earlier day, else the time of the check), and `ws.submit()` sends it with the DOI.
- **A path on the depositor's computer no longer reaches the deposit graph.** An artifact `locator` that was an absolute path to a file outside the workspace was written to `battinfo.json` as the artifact's `dcat:downloadURL`, user name included. A local locator the deposit does not carry is now written as its file name only when it is an absolute path, a `file:` URI or a path that goes up a folder, and a relative one stays as it was.
- **A coin case's coating and a cell's name reach the JSON-LD.** `housing.case.coating` and `cell_instance.name` were accepted by the schemas but never emitted.
- **A cell spec's manufacturer keeps its link to the organization record.** The spec node wrote only the manufacturer's name and dropped `manufacturer.id`, so the link to the organization record (and through it to ROR and Wikidata) was lost; it is now the manufacturer's `@id`.
- **A dataset's creators, publisher and `same_as` reach the JSON-LD**, as `dcterms:creator`, `dcterms:publisher` and `schema:sameAs` (the terms the schema model names). A person's or organization's `same_as` (ORCID, ROR, Wikidata) is the node's `@id`, an affiliation's included.
- **A deposit's member dataset keeps what its record states.** Its own creators, publisher, publication and DOI win over the deposit's, as its licence already did; before, the publication graph replaced the creators with the deposit's and dropped the rest.
- **An electrode's and an electrolyte's manufacturer, supplier and product ID reach the JSON-LD**, as they already did for the separator and the case.
- **A manufacturer or supplier given as an organization object reaches the JSON-LD.** Component records already allowed one, but the writer took only a name and dropped the object.
- **An electrode may be a monolithic `material` alone**, such as a lithium-metal counter electrode, as the field's description already said; the schema rejected it unless another field was present.
- **Cells of a second cell spec can reuse the first spec's labels.** `ws.add("cell")` looked a serial number or name up across every cell the workspace held, whatever its spec, so `C01` of a second spec was never created and its tests and datasets were saved against the first spec's `C01`. A label is now held only by a cell of the same spec, so a re-run still adds nothing, and once two specs have a `C01`, `ws.add("test", cell="C01")` raises `ValueError` listing both cells with their specs; pass the cell object or its IRI.
- **The cell-conformance graph test checks each cell's own spec link.** It counted every `dcterms:conformsTo` edge in the corpus, which cell instances do not emit, and passed only because the counts happened to match; it now requires every cell instance to link its spec through `schema:isVariantOf`.
- **A folder that has `.battinfo/` but no workspace in it opens as a new workspace.** `battinfo.workspace()` took any folder with a `.battinfo/` directory for a workspace made before this release, so after the QUICKSTART, `publish(spec, destination="local")` or a `.battinfo/config.yaml` it minted `https://w3id.org/battinfo/{segment}/{uid}` for good and refused `base="https://w3id.org/battinfo/id/1001/"`. A folder is now such a workspace only when its `.battinfo/` holds a `workspace.json` or a saved record under `records/`; otherwise it records its base and mints under `/id/1001/`, and a new workspace given `base="https://w3id.org/battinfo/"` writes a `workspace.json` without a `record_base`.
- **A reference finds its record under either form of the record's IRI.** In a folder whose records are under `/id/1001/`, `save_cell_instance`, `save_test` and `save_dataset` refused a reference written in the old form as not found, `validate_references_report` reported `reference.missing` for a reference in the form the folder did not hold, and a query with `id=` in that form returned nothing. The reference check, inside a `bulk_save_session` too, and the `id=` filter of the `query_*` functions now read `https://w3id.org/battinfo/{segment}/{uid}` and `https://w3id.org/battinfo/id/1001/{segment}/{uid}` as one record. An old-form reference saved into a folder under `/id/1001/` stays as written, and the same uid under another prefix is still another record.
- **A deposit graph holds one node for a cell spec that a cell names by the other form of its IRI.** A cell whose `cell_spec_id` was `https://w3id.org/battinfo/id/1001/spec/{uid}`, deposited with the spec saved as `https://w3id.org/battinfo/spec/{uid}` or the other way round, got a second `BatteryCellSpecification` stub under the IRI it wrote, and its `dcterms:conformsTo`, `hasDescription` and `schema:isVariantOf` pointed at the stub. The cell now links to the spec node the graph holds and takes the battery classes that spec describes, and cells that name a spec outside the deposit in both forms share one stub.
- **The unit `C` is the C-rate unit on a C-rate only.** In a test protocol's JSON-LD, a temperature, a duration or any other quantity written with the unit `C` was published with `hasMeasurementUnit` `electrochemistry:AmperePerAmpereHour`, and validation passed it without a word. `C` now gets that unit on a `c_rate` condition, setpoint or cutoff, and on a `current` cutoff written in `C`, which the step model reads as a C-rate cutoff; on any other quantity it is written as `schema:unitText`, and the JSON-LD export and validation both warn `semantic.unit_unmapped`. `C` is not read as the degree Celsius or the coulomb, and `battinfo.jsonld.resolve_unit_iri("C")` returns nothing unless it is called with `c_rate=True`.
- **The Zenodo deposit graph carries what the test, cell and dataset records hold (#472).** A test node takes the test's name, description, status and as-run conditions, the conditions built as the test's own JSON-LD builds them; it was labelled after its protocol and cell, so tests of one cell under one protocol shared a label. A cell node carries its `measured` block as typed `MeasuredProperty` quantities, each with the conditions of the measurement, and so does the cell's own JSON-LD, which dropped the block too. A dataset node carries `schema:variableMeasured` and `schema:isBasedOn`, which the dataset's own JSON-LD now writes as well. The conformance annotation, the IRIs and the cell-spec node are unchanged, and member datasets still carry no publication date.
- **The preview's summary says what refuses a deposit.** It reads `Gold-standard: N error(s), M warning(s). ws.zenodo() refuses a deposit with errors; warnings do not stop it.` instead of asking to address both.
- **A saved dataset no longer claims to be published.** A save gave every dataset without a `published_at` its `created_at` as one, so each saved record, and its JSON-LD (`schema:datePublished`, `dcterms:issued`), dated a publication that had not happened. `published_at` now stays empty until the dataset is published, a stated one is kept, and a re-save of a dataset without one no longer reports a change. `ws.zenodo(publish=True)` sets it on each dataset record of the deposit that has none, to the time of the publish call, or to midnight UTC of the publication date Zenodo reports when that is an earlier day and the dataset existed by then. A draft or a sandbox deposit sets nothing, and a dataset in a new version keeps the date it was first published. A record saved before this change keeps the date it was given until it is saved again from a session that adds the dataset anew. Four example datasets lose the save-time `published_at` they carried.
- **A deposit's RO-Crate is valid when a creator or contributor has no ORCID.** `ws.zenodo()` and `ws.preview_rocrate()` wrote each person, and their affiliation, inside the root dataset, with an `@id` only when an ORCID was given, so a person without one made the crate fail validation (`no @id in {...}`), and a valid one was still not the flattened JSON-LD RO-Crate 1.1 asks for. People and organisations are now entities of their own in the `@graph`, which the root and each person reference by `@id`. A person's `@id` is the ORCID URL, else `#person-` and a slug of the name; an organisation's is the ROR URL (`affiliation_ror`), else `#org-` and a slug of the name. Two names that give the same slug get a short sha256 of the name appended, so they never share an `@id`. Someone listed as a creator and as a contributor is one entity, which keeps the contributor `type` as `roleName`. An entry without an ORCID is never taken for a person who has one, even under the same name. `ws.validate_rocrate()` now also fails a crate that describes an entity in place or points at a `#` identifier it does not describe, and given a file it checks that file. `ws.zenodo()` runs the same check on the deposit's crate before it contacts Zenodo; what it finds is a warning and never stops the deposit, and without the `publish` extra the warning says so. `ws.preview_rocrate()` prints the result.
- **A parquet data file places its test and dataset in time.** `ws.add()` read the measured period from the `unix_time_second` column of CSV files only, so the tests and datasets of parquet files got no `started_at`, `ended_at` or `temporal_coverage`. A parquet file now gives the span its footer statistics record for that column, so no data is read, and the column of its first and last row groups when a row group has no statistics. Both ends must lie between 2000 and 2100, and a null or NaN row is passed over. Reading parquet needs pyarrow (the `tabular` extra); without it the period stays empty and `ws.add()` warns. Test and dataset IRIs do not change: a test or dataset that shares its seed with another, and is re-minted from its content, is seeded with the period and media type a parquet file used to give, and a record saved before is updated in place.
- **Parquet files carry the media type IANA registered, `application/vnd.apache.parquet`.** `ws.add()`, the deposit graph, its RO-Crate and the publication package wrote `application/x-parquet`, which IANA lists as a deprecated alias, and the deposit graph built its `dcat:mediaType` IRI from it, an address that does not resolve. A saved record keeps the media type it holds, and every JSON-LD writer, the record-level ones and the resolver's too, writes the registered type in place of the alias. The publication package and the local workspace now take a file's media type from battinfo's table (`.csv`, `.tsv`, `.json`, `.jsonld`, `.h5`, `.hdf5`, `.parquet`), then from the table Python ships, and never from the computer's own table, such as the Windows registry, which can give `application/vnd.ms-excel` for a CSV file, or a Linux system's `/etc/mime.types`. So `.parquet`, `.jsonld` and `.hdf5`, which Python's table lacks, now get their types on every platform instead of none or `application/octet-stream`.
- **A deposit names the BDF version its data files follow, or none (#473).** Every BDF data file in the deposit graph named the BDF 1.2.0 table schema as `dcterms:conformsTo`, whatever version it follows. `ws.zenodo()` and `ws.preview_jsonld()` take `bdf_version=`, such as `"1.3.0"`, and then name `.../battery-data-format/1.3.0/schema`. Without it, and in a publication package, they name the unversioned `.../battery-data-format/schema`, since a data file does not record its version; `battinfo.ws.BDF_TABLE_SCHEMA_IRI` is now that IRI. A malformed version stops the call before anything is made.
- **Messages about a record IRI name both of its forms.** Errors, CLI help and field descriptions said an IRI must look like `https://w3id.org/battinfo/spec/{uid}`, although the checks behind them also accept `https://w3id.org/battinfo/id/{prefix}/spec/{uid}`. They now share one wording, `battinfo.namespace.record_iri_forms()`, which names `https://w3id.org/battinfo/id/{uid}` too where a field takes a shared thing, and no check changed.
- **An ORCID is recognised by the host of its URL.** The DataCite metadata of a publication package took any `sameAs` that contained `orcid.org/` for an ORCID, and the Zenodo deposit graph took a record contributor's `same_as` for one whenever it ended in an iD, so `https://evil.example/orcid.org/0000-0002-1825-0097` was credited as that ORCID. An ORCID is now an iD, or a URL on `orcid.org` or `www.orcid.org` whose path is one iD, with or without `http://` or `https://` in front, and `ws.contributor()` and a deposit's `creators=` read it the same way.
- **A publication package names its creators' ORCID iDs.** The DataCite metadata and the DCAT export read a creator's or publisher's link from `sameAs`, a key the `Dataset` model stores as `same_as`, so no creator got a name identifier and no publisher a page link. Both now read `same_as`.
- **A dataset with a table group can be saved.** The dataset schema required a table group's list under `table`, while `csvw_table_group()` and the `Dataset` model write `tables`, the key CSVW uses, so every save of one failed with a schema error on `main_entity`. The schema now names the property `tables`; a record written with `table` no longer validates against the schema itself, but battinfo still reads it, and [the erratum to section 11.1 of IDENTIFIER_POLICY.md](IDENTIFIER_POLICY.md#erratum-changes-made-in-place-before-080) lists the change.
- **Schema descriptions of a record IRI name both of its forms.** In 10 schemas, 22 descriptions of a record's own IRI showed `https://w3id.org/battinfo/{segment}/xxxx-xxxx-xxxx-xxxx` alone, beside a pattern that also accepts the same IRI under `https://w3id.org/battinfo/id/{prefix}/`. Each now names both, in the wording the reference fields already use, and a test fails when a description beside a record IRI pattern shows one form alone. No pattern or other rule changed.
- **A dataset person's `orcid` is saved as their `same_as` link, and a publisher is an organization.** A creator or funder given as `{"name": ..., "orcid": ...}` kept the `orcid` key, which the dataset schema has no place for, so the save failed; `battinfo.Dataset` now writes `https://orcid.org/<iD>` as the person's `same_as`, refuses a value that is not an ORCID iD with the error `ws.contributor()` gives, and refuses a `same_as` that names anything else. A publisher or an affiliation that states no `type` is an `Organization` whatever its other keys, where one given with an email was typed as a person; the schema's `Organization` has no `email`, so such a save is still refused, now for that key alone.
- **A dataset keeps the measurement conditions of each of its files.** `battinfo.Dataset` copied only the text fields and the checksum of a distribution, so `conditions`, the per-file conditions the dataset schema defines (the state of charge of one EIS file, for example), were missing from a `Dataset` built with them and from a new version of a published dataset made with `Dataset.from_record(record)`. The map is now carried as it is given, validation still judges its keys, and no dataset IRI changes.
- **A dataset keeps everything its `about` list names.** `Dataset.from_record` kept only the cell and test IRIs, so a cell spec, a material or an external URL in `about` was gone after `Dataset.from_record(record).to_record()`, and the example `dataset-nxv4-ecrt-9wnm-a2yt.json`, which is about a material and a cell spec, came back with no `about` at all. The new field `related_ids` holds every entry that is neither a cell nor a test, and a save writes the cells, then the tests, then those. An external URL with `/cell/` or `/test/` in its path is no longer taken for the dataset's cell or test, and no dataset IRI changes.
- **Each file inside a zip archive is a node of its own in the deposit graph.** In a deposit zipped with `bundle="single"` or by test kind, every file in an archive took the archive's URL as its `@id`, so an RDF reader saw one distribution with several names, checksums and tests, claimed by every dataset. Such a file now has the archive's URL with its name in the archive as the fragment for its `@id` (`https://zenodo.org/records/1234567/files/data.zip#C01.csv`), `dcat:downloadURL` still names the archive, and a processed file names the node of the raw file it was derived from. The graph of a deposit that is not zipped is unchanged.
- **The graph of a new version names the files that version holds.** `ws.zenodo()` builds the deposit graph before it moves the dataset records to the new version, so each member dataset's `schema:url` named the file in the previous version, beside a `dcat:downloadURL` and a sha256 of the new one. A dataset's `schema:url` is now the URL under which this deposit holds the file, or its archive in a zipped deposit, for a changed file and for one taken over unchanged. A first version and its draft are written as before, and a copy in R2 storage stays the dataset's URL.
- **An organization given with an email is refused when the `Dataset` is made, not at save.** A publisher, a creator or funder typed `Organization`, or a person's affiliation, given with an `email` kept it, and the save failed with `schema.additionalProperties`, since no schema's `Organization` has an email. `battinfo.Dataset` and `Dataset.from_record` now raise a `ValueError` that names the organization and says to leave the email out or give the organization's web page as `url`. A person keeps their email as before, and no schema changed.
- **The Zenodo form gets each person and the licence in the shape Zenodo takes.** `ws.zenodo()` put each creator and contributor on the deposit form nearly as given, so a list of affiliations, an affiliation given as an object, an `affiliation_ror` key or any other key reached Zenodo, which would refuse the metadata only after the draft existed, and a licence such as `CC-BY-4.0` went as written. Each person on the form now has `name`, `affiliation`, `orcid` and, for a contributor, `type`, and nothing else, with several affiliations as one text joined with `; `, an affiliation object as its name and the ORCID as the bare iD, and the licence goes as the lower-case id `ws.license()` keeps. The deposit graph and the RO-Crate keep each organisation and its ROR as before, and a person given in the shape the form takes goes as before.
- **`Registry.download(dest=...)` keeps each dataset's file in a folder named after the dataset's uid.** With `dest` the file was saved as `<dest>/<file name>`, so two datasets that each have a `cycling.csv` shared one path, and the second download overwrote the first or, when the records state no checksum, was given the first dataset's file without a word. It now goes to `<dest>/<uid>/<file name>`, as the cache already keeps it under `files/<uid>/`, and a file saved straight under `dest` by an earlier version is fetched again into the new folder.
- **A test spec's `cycles` takes any whole number.** `TestSpec(cycles=100)` repeats the steps 100 times, but `"100"`, `100.0` or `numpy.int64(100)`, given to the model or held in a test-spec draft that `ws.load()` reads, was dropped without a word and the steps ran once. Such a value is now read as the number, and anything else, `True`, `2.5` and `"1e2"` among them, raises `ValueError` naming it. An `int` gives what it gave before, and no test-spec IRI changes.

### Added

- **Chemical substances get pinned, machine-verifiable identity (0.8.0
  core-features ruling; PR #371 un-parked).** A shipped vocabulary
  (`tools/substances/seed.csv` -> `build_vocab.py` ->
  `data/vocab/substances.json`) maps the symbols battery people write
  ("EC", "LiPF6", "TTE") to InChIKey (canonical), PubChem CID, CAS,
  SMILES, and the chemical-substance EMMO class; `battinfo.substances`
  resolves and stamps identity at authoring time (exact-match only,
  record slot breaks symbol collisions, did-you-mean on typos);
  components and salts gain five optional identity fields; the JSON-LD
  emits `schema:inChIKey` / `schema:smiles` and the PubChem page as
  `schema:sameAs` on the physical substance nodes - placement checked
  against the description-pattern rulings (chemistry literals ride
  physical individuals; a compound page is a reference page, not a
  class or a SKOS concept). Save gates warn (never error) on
  unresolvable names. The seed gains a hand-verified `preferred_cas`
  override - PubChem's ionic-form LiTFSI entry lists 2043073-41-0
  while the literature cites the neutral-salt 90076-65-6, so the
  reviewed number wins over the first synonym.

- **Equipment, equipment specs, and channels emit JSON-LD (0.8.0
  core-features ruling).** The last "no JSON-LD emitter" gaps close. An
  equipment spec follows the description pattern like every other
  product: catalogue facts on the `[Description, schema:ProductModel,
  schema:CreativeWork]` node, the described unit (instrument class +
  `schema:Product`) under `isDescriptionFor` as `<spec-IRI>#described`,
  and quantities as named `schema:PropertyValue`s - lab hardware sits
  outside the battery vocabulary and battinfo mints no domain classes
  for it. A standalone equipment record emits the SAME node shape the
  deposit graph builds for `hasTestEquipment` targets (instrument class
  + `prov:Entity`, serial number, location, the spec seam as
  `hasDescription`/`dcterms:conformsTo`/`schema:isVariantOf`), so both
  doors agree about a unit; channels carry `schema:isPartOf` +
  `schema:position`.

- **Organizations become first-class records (0.8.0 core-features
  ruling).** The documented triple gap closes: `create_organization` /
  `save_organization` / `query_organizations` (new IRIs mint
  deterministically from the normalized name, so re-creating "A123
  Systems" collates instead of duplicating; existing random-minted IRIs
  stay valid), a JSON-LD emitter (pure schema.org - `schema:Organization`
  with `Corporation`/`ResearchOrganization`/... stacked when the type IS
  a schema.org class, `same_as` as the Wikidata/ROR identity anchors,
  hosted records context), and an entities-registry kind, which puts
  organization records on the same validation path as every other
  family. The family's keys go snake_case (`legal_name`,
  `founding_date`, `parent_organization`, `address_country`, ...); the
  original camelCase spellings stay accepted forever as deprecated
  aliases - as kwargs and in stored records - and normalize on
  round-trip. Packaged examples rewritten to the canonical keys.

- **Cell geometry gets a home (BPX Cell-block ruling).** `electrode_area`
  and `external_surface_area` join the curated property vocabulary
  (EMMO `Area`), beside the existing `volume` - as-designed engineering
  facts of the cell. `from_bpx` maps the BPX Cell fields onto them and
  `to_bpx` fills the BPX-required `Electrode area [m2]` from the spec;
  Cell fields with no spec home (temperatures - stated conventions -
  and the electrode-pair count) are carried verbatim in
  `BpxImportResult.extras` and re-emitted by `to_bpx(cell_extras=...)`,
  so the whole Cell block round-trips. The two Cell-import warnings now
  name every key instead of truncating at eight.

### Changed

- **Nineteen quantity keys stop emitting minted `battinfo:` fallbacks and
  type as their published EMMO classes.** An audit of the parameter-claims
  corpus found the curated property map had never been wired for the
  parameter vocabulary, so every claim quantity except thickness emitted a
  `battinfo:` camelCase term with no ontology entity behind it. The
  keys with existing upstream classes now resolve: density,
  porosity, ocp (OpenCircuitPotential, for a scalar OCP only: an OCP table or expression, the form BPX always uses, is a schema:PropertyValue with no EMMO class), particle_radius,
  reaction_rate_constant, specific_capacity, stoichiometry_min/max
  (Minimum/MaximumStoichiometricCoefficient), surface_area_per_volume
  (VolumetricSurfaceArea), max_concentration, ionic_conductivity,
  electronic_conductivity, transference_number
  (ChargeCarrierTransportNumber), electrolyte_diffusivity
  (ChargeCarrierDiffusivityInElectrolyte), conductivity_activation_energy
  (ActivationEnergyOfElectrolyteConductivity), series_resistance
  (InternalResistance), and areal_mass (AreaDensity). Per the ratified
  depth rule (domain ontology carries base quantities plus at most one
  axiomatized facet; pre-coordinated parameter classes belong to
  application ontologies with bridge axioms; polarity/species/model
  context rides the graph, never the class name),
  diffusivity_activation_energy and reaction_rate_activation_energy type
  as the generic ActivationEnergy with the of-what carried by key, label,
  and claim structure. A key with no published class gets no invented
  one; see the entry on unmapped properties under Fixed above.

- `ws.status()` and `ws.pending()` now send the publisher API key from `ws.login()` (or `BATTINFO_ADMIN_TOKEN` when set). The registry's workspace views became credentialed because they list staged, not-yet-public submissions; without a key these two calls now print a hint and return an empty list instead of listing the queue.

- **BPX import drops nothing silently (parameter-plan Phase 0).** The
  `User-defined` block — BPX's extension point, previously ignored without
  a word - is now reported key-by-key, and unrecognised Parameterisation
  blocks are named. Header lineage rides the parameter-set record:
  `Description` as the record description and `References` as the
  provenance citation (verbatim as a note when it is not a URL/DOI),
  beside the model context the importer already stamped. A synthetic
  full-DFN golden fixture (structural twin of a published BattMo export,
  fabricated values - the original is GPL-3.0) pins the contract: every
  value in the file becomes a claim, the record's annex, or a named
  warning.

- **Parameter-set records emit against the records context.** The
  parameter-set JSON-LD - the payload the BPX "Metadata" seam embeds -
  now carries the hosted versioned records context
  (`context/records/v1.json`) instead of the live EMMO context, and every
  vocabulary parameter's terms resolve in it. License slugs
  (`cc-by-sa-4.0`) map to their absolute SPDX page IRI instead of
  emitting as relative IRIs; unknown values emit as literals, never
  broken links (applies to dataset records too).

- **The described individual gets a name: `<spec-IRI>#described` (JSON-LD
  dialect change, red-team ruling).** Every spec family's `isDescriptionFor`
  individual is now skolemized with the hash form of the spec's own IRI -
  dereferencing it fetches the spec document, repeated ingest merges instead
  of duplicating the physics, and the design becomes addressable from tests
  and BOMs. Nothing changes logically: no identity with any instance is
  asserted, and the existential-witness reading survives verbatim.
  `*_spec_id` reference edges now resolve to the target's described
  component (`hasElectrolyte -> <electrolyte-spec>#described`) - a physical
  relation lands on a physical individual, never on the Description
  document the range axioms would otherwise mistype.

- **Declared-value semantics tightened (red-team ruling).** `value_basis:
  "Nominal"` co-types as `ConventionalProperty` (EMMO's `NominalProperty`
  is VIM's no-magnitude property - colour, blood type - so it was a false
  claim on a numeric rating; upstream ask filed on `NominalBatteryProperty`
  too). Conditions on a declared value emit as named
  `schema:valueReference` qualifiers - the `isOutputOf ->
  BatteryMeasurement` subtree now appears only on `Measured` values, since
  it asserts a real process occurred. `voltage_reference` rides
  `schema:valueReference` everywhere (never `hasMetrologicalReference`,
  whose exactly-one slot the unit already fills - a second filler entailed
  `owl:sameAs` between the volt and the reference electrode). Material
  identity anchors (`schema:sameAs`, `skos:exactMatch`) move from the
  described substance to the spec node: `exactMatch` is symmetric and
  transitive, so on the witness it conflated every supplier's grade
  through the shared Wikidata IRI.

- **Format/IEC disjointness guard.** `cell_format: cylindrical` +
  `iec_code: cr2032` used to stack owl:disjointWith classes on one
  individual, making any merged graph OWL-inconsistent from one typo. The
  IEC code (the more specific claim) now wins with a warning; each
  `iec_code` entry in `entity_type_map.json` declares its format family.

- **ProductModel persona rounded out.** The described cell carries the
  ontology's own `hasIECCode` datatype slot beside `schema:productID` on
  the spec, and the spec node mirrors `schema:weight`/`height`/`width`/
  `depth` from the EMMO quantities so a schema.org-only consumer sees the
  product's dimensions (the EMMO encoding stays authoritative).

- **`electrode_spec.kind` becomes `active_material_kind`.** The field names
  the electrode's active material, so it now says so - a bare `kind` on an
  electrode reads as the electrode's form (porous, foil, rotating-disc), not
  its chemistry. The old spelling stays accepted as a deprecated alias (the
  `kind=` kwarg included) and normalizes to `active_material_kind` on
  round-trip; the packaged examples are rewritten to the canonical key.

- **The description pattern is complete: cell and material specs emit as
  descriptions (JSON-LD dialect change).** The last two spec families
  carried their physical payload on the specification node - a reasoner
  would classify the document as an electrochemical cell. Every
  EMMO-axiomatized physical fact (hasProperty quantities, electrode /
  electrolyte / separator / housing composition, construction, role
  holders, reference merges) now rides the described battery under
  `isDescriptionFor`; a material spec types `[Description,
  schema:ProductModel, schema:CreativeWork]` with the substance node
  (chemsub class, identity anchors, formula, properties) on the described
  individual. Spec nodes carry three personas by design: the EMMO
  information artifact, `schema:ProductModel` (newly stacked on every spec
  family) carrying the catalogue facts - name, manufacturer, brand, codes
  - in their documented schema.org home, and `schema:CreativeWork` for the
  record, with instances linking by `hasDescription` and
  `schema:isVariantOf`. The described individual is an existential
  witness: satisfied by at least one conforming unit, no identity asserted
  with any instance, epistemic status carried by the property-nature
  classes (documented in the cells design notes). The package importer reads the
  new location with old-shape fallback; published records stay valid
  forever - the old shape simply stops being produced, and the Flores v5
  corpus rebuild republishes in this final shape.

- **A housing is the enclosure assembly; all its parts ride
  `hasConstituent`.** EMMO's own definitions separate the case (the
  container) from the lid that closes it and the terminals, seals, and
  hardware beside it - the housing record describes that assembly, not a
  Case. Its described individual now types `ElectrochemicalComponent` (no
  `CellHousing` class is published; it joined the upstream ask list with
  `hasHousing` and `hasLid`) instead of the semantically empty
  `schema:Product` alone, and every part - the case (typed
  `CoinCase`/...), the cap (`CellLid`), terminals, seals, springs, spacers
  - lists uniformly under `hasConstituent`. This also retires the
  emission of `hasTerminal`, a relation with no term in the context. Cells
  keep the published `hasCase` pattern for their case.

- **Every component spec emits as a description, not the component.**
  Separator, current-collector, housing, and electrolyte specs had the same
  category error the electrode spec did: the JSON-LD node was typed as the
  physical thing. All spec records in these families now emit
  `[Description, schema:CreativeWork]`, and the ENTIRE physical node moves
  to the anonymous individual under `isDescriptionFor` - the class stack
  (`Separator`, `[CurrentCollector, Aluminium, Foil]`, `CoinCase`,
  `OrganicElectrolyte`, ...) and the physical relations and quantities
  (`hasCase`, `hasSolvent`, `hasCoating`, `hasConstituent`,
  `hasProperty`, the electrode's active-material seam and manufacturing
  route). The spec node keeps only artifact facts: id, name, manufacturer,
  citation. Instances keep their physical typing.

- **An electrode spec emits as a description, not an electrode.** Its
  JSON-LD node was typed with the physical electrode class
  (`GraphiteElectrode`, ...); a spec is an information artifact, so it now
  types `[Description, schema:CreativeWork]` - EMMO's `Description` being
  the parent class `BatterySpecification` itself subclasses - with the
  physical class stack on the anonymous individual under `isDescriptionFor`,
  the cell-spec pattern. When an `ElectrodeSpecification` class is published
  upstream (it is on the ontology-additions ask list) it replaces the
  generic `Description`. Electrode instances are physical objects and keep
  their typing.

### Changed

- **Electrolyte solvents lose their wrapper: `solvent` takes one or many.**
  A pure solvent is a single component object, a mixture is a list - no
  `solvent_mixture: {component: [...]}` level. The old spelling stays
  accepted as a deprecated alias and normalizes to `solvent` on round-trip
  (a wrapper carrying facts of its own is kept verbatim rather than
  silently flattened). Emission under `hasSolvent` is unchanged.

### Deprecated

- **`salt.cation` / `salt.anion` on electrolyte specs.** The salt's ions
  follow from its material identity - the kind resolves to the
  chemical-substance class, and `material_spec_id` cites the powder record
  - so they are never retyped in the formulation. The keys stay accepted so
  existing records keep validating; the emitter never read them.

### Fixed

- **Electrolyte composition fields are plain kwargs.** The generic
  component creators' first parameter was named `family`, colliding with
  the electrolyte's own `family` field (organic/aqueous) and forcing
  composition through `body=`. The parameter is now `component_family`
  (positional use, the only use in the wild, is unaffected), so
  `create_electrolyte_spec(family="organic", salt=..., solvent=...)` works
  as it reads.

### Added

- **Termination shorthand + the one-liner import (protocol usability).**
  Structured steps accept comparison-string cutoffs - `termination:
  ["Voltage > 4.2", "C-rate < C/50", "SOC < 0.05", "Time > 30 min"]` - the
  spelling engineers and UCP's `ends` use, normalized to the structured
  form at construction (stored records never carry the string; bad
  quantities and unit/quantity mismatches fail with a pointed message).
  And `battinfo import-protocol <file>` makes the whole import path one
  command: sniffs the format (UCP YAML, aurora-unicycler JSON, PyBaMM
  text/config, bmgen JSON-LD; `--format` overrides), emits the canonical
  record to stdout or `--out`, links the source file as the
  source_protocol artifact with its sha256, surfaces the lossy-import
  notes, and mints a deterministic IRI from the file hash so re-running
  the import is a no-op, not a duplicate. The pybamm and bmgen importers
  gained the `source_sha256` parameter the others already had.

- **`import_ucp`: ionworks Universal Cycler Protocol importer.** The
  fourth member of `battinfo.interop.protocols` (beside aurora-unicycler,
  PyBaMM, and bmgen): parses a UCP document (dict, YAML/JSON string, or
  path) into a structured `method[]` TestSpec. Charge/Discharge/Rest/EIS
  steps map by mode (C-rate/Voltage/Current/Power), `ends` comparisons
  become any-of terminations (voltage, C-rate, current, capacity, SOC,
  time), named repeat blocks become nested groups, and the `global` block
  lands on the blessed conventions (`initial_state_of_charge`,
  `ambient_temperature`, `resolution` -> `record`). Computational content
  (Control, set_variable, goto actions, expression-valued fields) stays
  with the linked `source_protocol` artifact and is recorded as notes,
  never silently dropped. PyYAML is an optional dependency (dict/JSON
  input works without it).

- **SOC-based termination and the initial-state convention (protocol
  interop).** `soc` joins the termination quantities (schema enum, vocab,
  emission as `StateOfCharge`), so SOC-stepped procedures state their
  levels directly - the HPPC example now encodes its nine levels as
  explicit `soc`-terminated discharges instead of time-at-C/3
  approximations - and UCP-style state cutoffs have a landing place. A
  protocol that assumes a starting state declares
  `conditions.initial_state_of_charge` (unit "1"), the blessed key
  importers map initial-state settings onto; the EIS-at-50%-SOC example
  demonstrates it.

- **A test execution inherits its identity from the linked protocol.**
  `Test(protocol=...)` accepts the `TestSpec` object itself: kind, protocol
  name, and `protocol_id` all derive from the spec instead of being retyped
  on the execution (an explicitly authored `kind=` still wins). The tests
  exemplar teaches the linked form. The GITT, HPPC, and rate-capability
  protocol examples gain full structured `method[]` step definitions
  matching their own descriptions, so their EMMO process graphs
  (`hasTask` chains with control and termination parameters) are no longer
  empty.

- **`spec_id=` is the uniform authoring shorthand.** Every instance creator
  (material, electrode, cell, equipment, and the generic component families)
  accepts `spec_id=` for its spec reference; the prefixed spelling
  (`material_spec_id=`, ...) stays accepted, and disagreeing spellings raise
  instead of silently picking one. Records are unchanged: they keep the
  self-describing `<type>_spec_id` key, so a fragment seen without its
  wrapper still says what kind of spec it points at.

- **Electrode genealogy: `parent_id` + `piece_id`.** A coating run
  makes one big source (a factory roll, a lab strip) and the electrodes that
  reach cells are cut from it. A cut piece now states which electrode record
  it was cut from (`parent_id`) and its label within that parent
  (`piece_id`, e.g. "disc-07", which joins the identity seed so siblings
  mint distinct IRIs; existing record IRIs are unchanged). Chains compose
  (roll -> sheet -> disc), each hop emits as `prov:wasDerivedFrom`, and the
  full lineage cell -> disc -> roll -> electrode-spec -> material-spec is
  walkable in the graph. The registry's reference-field machinery turns the
  new `*_id` field into forward links and a reverse cut-pieces panel on the
  parent once re-vendored.

- **Three-electrode cells are fully expressible.** The configuration
  existed in the `cell_configuration` enum but its distinguishing physics
  did not: `reference_electrode` was a bare string. It now accepts a full
  inline electrode holder (a lithium ring or wire is a monolithic
  `material=`) beside the legacy string, with a new
  `reference_electrode_spec_id` sibling; the `reference` role joins the
  role-typing rule; the holder emits as `hasReferenceElectrode` with
  `@type ReferenceElectrode` (a legacy string becomes a labeled typed node
  instead of staying record-only); and a latent bug is fixed where the
  enum value never reached the entity map, so `ThreeElectrodeCellDevice`
  now actually types the described device. Kept as a configuration of the
  cell record - the half-cell precedent - never a separate record type;
  the cell states its physical electrode arrangement, while the "vs what"
  of a measured voltage stays the quantity's `voltage_reference` datum.

- **Monolithic electrodes: `material` on the electrode holders.** A lithium
  counter is pure metal foil, not a coated electrode - there is no
  collector-plus-layer structure to describe. The inline electrode holder
  and the standalone electrode-spec gain `material` (a material-component:
  name / kind / material_spec_id / property) for uncoated electrodes;
  emission is the electrode's `hasActiveMaterial`, class-typed through the
  material map (which gains lithium metal -> `Lithium` and zinc ->
  `Zinc`). The half-cell exemplar's counter drops its coating wrapper for
  `{"material": {"name": "Lithium metal"}}`.

- **`coating.double_sided`.** A boolean on the electrode-coating block (the
  standalone electrode spec and the inline cell-spec holders share it)
  stating whether the current collector is coated on both sides or one. No
  EMMO class for coating sidedness exists, so it emits as a named
  `schema:PropertyValue` on the coating node until one is published.

### Changed

- **Measurement conditions ride the measurement, not the quantity (JSON-LD
  dialect change).** A quantity's `conditions` used to hang
  `hasMeasurementParameter` directly on the property node - a CHAMEO domain
  violation (a reasoner would classify the property as a process). They now
  emit on an anonymous measurement node the quantity `isOutputOf`, typed
  `BatteryMeasurement`, with each parameter carrying its condition key as
  `skos:prefLabel` and qualitative values as `hasStringValue` (never a fake
  quantity with unit "n/a"; `value_text` on a quantity likewise now emits as
  `hasStringValue` instead of `schema:value`). The test emitter gains the
  same shape: as-run conditions become typed `hasMeasurementParameter` nodes
  on the test node itself - the test is the measurement activity - beside
  the existing `schema:PropertyValue` copy. Already-published documents stay
  valid; the old flat shape is simply no longer produced. The hosted records
  context gains the new terms (append-only v1): re-vendor the registry
  context before publishing new-dialect records.

- **`voltage_reference` is a metrological datum.** "vs Li/Li+" qualifies the
  quantity itself, not the measurement: the `voltage_reference` conditions
  key (on quantities and on tests) now emits as EMMO's
  `hasMetrologicalReference` - the relation family `hasMeasurementUnit`
  belongs to; a potential carries two references, the volt as its scale and
  the reference electrode as its zero. Recognized couples (Li/Li+, Na/Na+,
  SHE, NHE, RHE, SCE, Ag/AgCl, Zn/Zn2+) resolve to class-typed
  reference-electrode nodes (`[ReferenceElectrode, LithiumElectrode]`);
  unrecognized notations keep an honest `MetrologicalReference` node
  carrying the text. Stating a counter electrode inside `conditions` is
  retired in the packaged examples: the datum is the reference couple, and
  the setup fact belongs to the test cell's own record.

- **A qualitative quantity needs no unit (the conditions ruling from #363).**
  The quantity schema required a unit even when the only value was
  `value_text`, which made honest qualitative conditions (`atmosphere:
  argon`, `voltage_reference: Li/Li+`) unrepresentable without a `"n/a"`
  unit hack. The unit requirement now exempts quantities carrying
  `value_text` alone; any numeric field still demands a unit. Applied across
  the quantity module, the cell-canonical `SpecItem`, the base-schema
  `Quantity`, and the cell-spec profile fragment.

- **`co_type` becomes `value_basis`; process condition keys take -ing names.**
  The basis on which a value is stated (Measured / Nominal / Rated /
  Conventional) is now authored as `value_basis` - `co_type` said nothing to
  a reader. And the advertised condition keys for processes follow the -ing
  convention that the direction-qualified capacity keys already use:
  `discharging_c_rate` / `charging_c_rate` (disambiguating the process
  "charging" from the noun "charge"). Both old spellings stay accepted:
  `co_type` as a deprecated schema alias that normalizes to `value_basis` on
  round-trip, the -e condition keys as tolerated inputs resolving to the
  same EMMO classes.

### Deprecated

- **`material_spec.electrode_polarity` and `material_spec.material_class`.**
  Polarity is an electrode property, never a material's, so
  `electrode_polarity` loses its authoring path entirely: the API kwarg is
  removed, the embedded-to-standalone bridge and `extract_material_specs`
  stop stamping it, and the packaged examples drop it — the schema accepts
  the key only so existing records keep validating. `material_class` is
  deprecated in favor of the kind's `roles` (strictly better information,
  multi-valued, curated); it stays accepted and importers still write it,
  slated for removal at the next record-shape version. The parameter-set
  claim scope named `electrode_polarity` is unrelated (it describes the
  electrode context of a measurement) and is retained.

### Changed

- **Material kinds carry `roles` (a list), replacing the single-valued
  `family`.** The old axis forced one role onto substances that legitimately
  play several and took sides on active materials (`active_anode` /
  `active_cathode`) — but roles are system-relative: graphite is the positive
  electrode of every lithium-counter half cell, FEC is both co-solvent and
  additive, CMC both binder and thickener. `roles` lists the use-site slots a
  substance is known to fill (coating roles, electrolyte constituents,
  component films/foils/coatings); it is informative, never normative — no
  validator rejects a use outside the listed roles. `active_material` is the
  one load-bearing role: it gates `electrode_spec.kind` and anchors reference
  properties. VC is refiled from solvent to additive; NMP carries an empty
  list (a processing solvent fills no composition slot). With the sides gone,
  the polarity-derivation chain retires: `create_electrode_spec` stamps
  `polarity` only when authored, the emitted `@type` carries a polarity class
  only for authored polarity, `semantic.electrode_polarity_conflict` is
  removed, and `electrode_polarity_for_kind` (never exported from the package
  root) is gone. Vocabulary 0.2.0 → 0.3.0. The registry re-vendors
  `material_kinds.json` after this merge.

### Fixed

- **The `modes` facet recurses into step groups.** A cycling protocol wrapped
  in a repeat group faceted as `modes: ["group"]`, so any consumer filtering
  on `modes` missed every cycling protocol; `control_modes`, `directions`,
  and the `has_*` flags already recursed. `modes` now lists leaf-step modes
  in first-encounter order and never contains `group` — group nesting stays
  visible in the method graph itself. Facets are stamped at publish time, so
  already-published records carry the old shape until re-emitted (#361).

- **Registry listings paginate; lookups no longer miss older records.** A
  single GET of `/resources` is capped by the server at one page (100 rows,
  newest first), and both the cell-spec search cache and the cell/serial
  lookup treated that first page as the whole catalog. Once the corpus
  outgrew a page, `ws.search` reported registered specs as missing and the
  cell lookup silently re-minted IRIs for serials that already had canonical
  ones (#340, #341). The client now pages with `limit`/`offset` until the
  listing is exhausted, and stops safely against a registry that predates
  pagination support.

### Added

- **`Step` gains an optional `step_id`.** A test-protocol method step can now
  carry the identifier assigned to it in the test program or schedule. The
  field name and semantics align with BDF `step_id`, but BattINFO does not
  depend on the BDF ontology; the field is not zero-based, contiguous,
  monotonic, or unique. `step_id` is unset by default and omitted when not
  given.

- **`theoretical_specific_capacity` joins the parameter vocabulary.** The curated
  material-kind reference anchors (graphite 372 mAh/g, silicon 3579, lithium
  metal 3862, LFP 170) are theoretical stoichiometric capacities, while
  `specific_capacity` is defined as the practical reversible value a design
  tool may trust. They get their own key so the anchors can be published as
  claims without a theoretical value ever satisfying a model tier's
  practical-capacity requirement. No tier contract changes.

- **Parameter sets emit JSON-LD and reach the deposit graph.** The exemption #347
  recorded is repaid: a parameter-set record now emits as one `schema:Dataset`
  node whose claims hang off the claim batch, not the target — asserting Chen
  2020's diffusivity directly onto graphite would collapse "this source claims
  X" into "X", which is the epistemic distinction the claim model exists to
  keep. The target rides `schema:about` (a `material_kind` types itself from the
  curated vocabulary and identifies as its chemical-substance class IRI, exactly
  like a material node; spec targets stay plain references so the described node
  lives in its own record). Scalar claims go through the same EMMO quantity
  emitter every component uses (`hasProperty` with real units and the labeled
  fallback for terms EMMO lacks); curve and expression claims ride
  `schema:variableMeasured` as PropertyValues — the expression string is carried
  verbatim, a curve is described (points, x-quantity, hysteresis branch) without
  restating the table the record file beside it already ships. Per-claim
  provenance class, method, and citation overrides survive onto each claim node;
  the record-level citation rides the dataset node. `record_to_jsonld` accepts
  `"parameter-set"`, and the kind moved from `DEPOSIT_COVERAGE_EXEMPT` to
  `DEPOSIT_STANDALONE_KINDS`, so published parameter sets are described nodes in
  every deposit rather than files a reader must open blind.

- **Parameter claims: the `parameter-set` record type.** Simulation parameters now have a home as *claims*: one record = one source (paper, BPX file, lab fit) making claims about one target — a curated `material_kind` ("graphite", "nmc811"), a specific `material_spec_id`, or a `cell_spec_id` for fitted sets and build parameters. Many records may claim values for the same parameter of the same material; the spread across sources is the point, and `battinfo.parameters.collate_claims` folds any number of records into `{parameter: [claim, ...]}` with per-claim source context. Each claim carries exactly one of `quantity` (scalar with unit/conditions), `curve` (tabulated y(x), e.g. an OCP with a hysteresis `branch`), or `expression` (a BPX-style function string kept verbatim), plus its own `provenance_class` (measured/fitted/literature/assumed/derived); the record-level provenance block carries the source citation. IRIs mint under `dataset/` with a uid derived from (target, scope, name), so re-importing the same source is idempotent. Parameter sets minted under `spec/` before 2026-10-11 are superseded by `dataset/` records; see "Changed (breaking — identifiers)" above.

  The shipped parameter vocabulary (`data/vocab/parameters.json`) defines the canonical keys, their physical scopes and units, and the model-tier completeness contract: `battinfo.parameters.completeness()` answers "which of bote/spm/spme/p2d can this material's claims support, and what is missing" — the same machine-readable contract downstream surfaces vendor so every consumer applies identical rules. Unknown keys are tolerated (tolerant-import policy) but never count toward a tier.

  Surface: `create_parameter_set` / `save_parameter_set` / `query_parameter_sets` / `template_parameter_set` on `battinfo.api`; `ws.add("parameter_set", name=..., material=..., claims=[...])` queues through the same stamp path as materials, so contributor/license/funding reach the records. `from_bpx_parameters` / `import_bpx_parameters` read the physics blocks `from_bpx` skips into one parameter-file record (see "A BPX file is one parameter-set record" above). Parameter sets have a JSON-LD emitter and go into deposits as nodes of their own (`DEPOSIT_STANDALONE_KINDS`).

- **A cell instance can cite the electrodes built into it.** `cell_instance` gains
  optional `working_electrode_id` and `counter_electrode_id`, pointing at `electrode`
  records — the coated batch or punched disc, not the `electrode-spec` design the cell
  spec already links. #342 deferred this as "no natural slot", having looked at the
  fourteen fields the record then had; the genome review asked for it directly ("the
  electrode should be linked to material and cell", "the same number of electrode
  instances as cell instances"), and #345 had by then decided what such a link is
  called. So the slot is not missing, it is named, and named the same way the cell
  spec's role holders are: role is assigned by the cell, because the same disc is a
  working electrode in one build and a counter electrode in another.

  Emission is a linked node — the `@id` is the electrode record's own IRI, and the only
  thing the cell contributes is the role class, so the electrode's chemistry, design
  link and as-built values stay on the electrode record and merge onto one node instead
  of being restated where they can drift. The half-cell rule follows #345 exactly: under
  `cell_configuration: half_cell` the counter electrode also carries `ReferenceElectrode`,
  a second `@type` on the one node rather than a second relation. An instance states no
  configuration of its own, so it reads its spec — the same inheritance that already
  gives it its physical type. Where the spec is not resolvable (`record_to_jsonld`
  transforms one record; so does the w3id resolver) the counter electrode types as
  `CounterElectrode` alone, because silence about the configuration is not evidence of a
  half cell. The counter-is-reference rule now has one implementation,
  `electrodes.electrode_role_types`, which the cell-spec holder emitter also calls, so a
  half cell cannot say one thing on its spec and another on its cell.

  Authoring: `ws.add("cell", …, working_electrode_id=…, counter_electrode_id=…)` takes
  one IRI for a batch of cells punched from one web, or a list assigning one electrode
  per cell — the shape the corpus actually has. A list of the wrong length is refused
  rather than zipped short. The reference resolves like every other `*_id`
  (`reference.missing` / `reference.type_mismatch`), and the schema pattern is scoped to
  the `electrode/` segment, so aiming the field at a spec fails instead of silently
  duplicating the design link. The IRI is deliberately not in the cell's identity seed:
  folding it in would re-mint every published cell the day a lab filled the field in.

- **A quantity can state the spread of the sample it summarises (gap E7).** `value` and
  `unit` gain optional `standard_deviation` and `sample_count` on the same quantity —
  the component `property` map and the cell-spec/cell-instance spec set both. The Flores
  corpus had per-batch statistics and published them as prose ("`3.6472 +/- 0.3017
  mg/cm2` … n = 8 cells") in a `notes` string, because the model had a slot for the mean
  and none for the spread: a structured key would have been dropped by the emitter, and
  a second property key mapping to `ActiveMassLoading` would have collided with the
  first. The number describing how much a batch varied was therefore unqueryable, and
  invisible to the EES crosswalk that asks for exactly it.

  Emission attaches both to the property node they qualify, through
  `schema:valueReference` — the `qualifier_relation` the cell-spec profile has declared
  since it was written and nothing used — as named `schema:PropertyValue` nodes, the
  deviation carrying the quantity's unit and the count carrying none. Not an EMMO class,
  because there is not one: the pinned closure publishes no `StandardDeviation`,
  `Variance` or `SampleCount`. It does publish `MetrologicalUncertainty`, which is
  deliberately not used — a sample standard deviation over eight discs describes a
  population of distinct objects, not the uncertainty attributed to one measurand, and
  typing it as uncertainty would be a category claim of the same kind as the
  `CapacityFade` mapping fixed in 0.37.1. The gap and the flip-when-published wiring are
  in `docs/internal/ontology-additions-needed.md`. A zero deviation is published rather
  than suppressed (three of the corpus's twelve batches repeat one declared number on
  every row, so 0 is the finding); a spread stated in `%` rescales with the value into
  the `[0, 1]` fraction encoding; and the prose form stays valid, so the records already
  on Zenodo keep validating — they simply no longer have to say it that way.

  No context change for either addition: the electrode role terms were appended to the
  frozen v1 context by #345, and the statistics use the already-declared `schema:`
  prefix rather than minting a term.

### Changed

- **EMMO pins: domain-battery 0.20.1 → 0.20.2, domain-electrochemistry 0.36.0 →
  0.37.2** (chemical-substance 0.15.0 and EMMO 1.0.2 unchanged). The bundled
  domain-battery context is refreshed to the 0.20.2 release, and every EMMO IRI
  in the curated mappings, static label tables, contexts and generated vocab was
  re-verified against the new closure: no dangling or drifted reference outside
  the frozen v1 context.

- **`PrismaticBattery` points at the underscore-named twin.** domain-battery
  0.20.2 minted `battery_86c9ca80_de6f_417f_afdc_a7e52fa6322d` and deprecated the
  hyphenated original with `dcterms:isReplacedBy` (upstream issue #73). New records
  carry the twin; the validator still accepts the hyphenated IRI, and the frozen
  v1 context still serves it, so records published before the flip keep validating.

- **Seven quantity slots leave the `battinfo:` namespace** for classes published in
  domain-electrochemistry 0.37.1: `capacity_fade` → `CapacityFadeRate`,
  `charging_time` → `ChargingTime`, `maximum_power` and `power_capability` →
  `MaximumPower` (`PowerCapability` is its altLabel, so both keys share one class),
  `power_energy_ratio` → `PowerToEnergyRatio`, `round_trip_energy_efficiency` →
  `RoundTripEnergyEfficiency`, `capacity_threshold_exhaustion` →
  `EndOfLifeCapacityThreshold`. `capacity_fade` also stops being a category error:
  it used to point at `CapacityFade`, an `ElectrochemicalDegradationPhenomenon` on
  the Process branch, so a unit-bearing datasheet value was typed as a process.

- **The `battinfo:` vocabulary honesty check sees the whole source tree.** It
  matched only double-quoted CURIEs, so `bundle_generated.py` — where LinkML
  renders `slot_uri` metadata with single quotes — was invisible to it, along with
  46 terms it never had to account for. The inventory is now sourced from the
  schema and from every published context as well as the working one, because
  retiring a term from the working context must not un-publish its IRI: documents
  minted against v1 still expand to it. `assets/vocab/battinfo-records.ttl` grows
  from 8 to 46 declared terms, all of which now dereference.

### Fixed

- **The descriptor emitter read every canonical cell-spec as a full cell.**
  `to_jsonld(record, target="domain-battery")` normalises a cell-spec record into
  the descriptor shape, and that adapter copied identity, format, chemistry and the
  electrode bases but not `cell_configuration` or `reference_electrode`. A half cell
  published through the canonical node builder therefore typed as `BatteryHalfCell`
  + `HalfCellDevice` while the same record exported through the descriptor path
  typed as a plain cell — the two emitters disagreed on the one field whose whole
  job is to say what kind of cell this is. Both fields are carried across now, and
  the single reading of them (explicit configuration wins, `reference_electrode` is
  the fallback marker) lives in one helper the descriptor path, the canonical node
  builder and the new role-holder typing all share, so they cannot drift apart
  again.

- **The deposit graph dropped the whole electrode layer (readiness finding E2).**
  `_assemble_zenodo_jsonld` promoted standalone `material-spec` and `material`
  records to first-class deposit nodes and nothing else, so `electrode-spec` and
  `electrode` records were read off disk, never used, and absent from
  `deposit.jsonld`: 301 nodes for the Flores corpus's 323 records, with the
  processing routes, compositions and design values missing from the published
  artifact. Both types are now promoted with their full emission. The set is
  named in `ws.DEPOSIT_STANDALONE_KINDS`, and `tests/test_deposit_coverage.py`
  sweeps every registered entity kind against `ws.DEPOSIT_COVERAGE_EXEMPT`, so a
  record type that cannot reach a deposit is a test failure rather than a report
  footnote.

- **The inline electrode-spec seam was not authorable (readiness finding E1).**
  `positive_electrode.electrode_spec_id` was in the JSON schema, read by the
  JSON-LD emitter and vendored by the registry, but the pydantic `Electrode`
  holder is `extra="forbid"` and had no such field, so the seam
  `docs/electrodes-model.md` recommends could only be written by hand-editing
  the record. Added to the model, along with `CurrentCollector.material_spec_id`
  (the same schema-only seam on the foil material, now also emitted as
  `schema:isVariantOf`), which the extended parity guard found alongside it. The
  doc now says which of the two spec seams to prefer and why they state
  different things.

- **The semantic validator warned about electrode design values it maps
  (readiness finding E5).** `_component_property_terms()` listed the emitter's
  holder term tables one by one and was never extended with the electrode table
  added in #342, so a correct `areal_capacity` on an electrode spec warned
  `semantic.property_unmapped` — three warnings for zero defects in the Flores
  corpus, breaking the invariant the helper's own docstring claims.
  `_MATERIAL_PROPERTY_TERMS` had drifted the same way for eight more keys
  (`bet_surface_area`, `specific_capacity`, `particle_size_d50` and friends). The
  emitter now exports one registry, `COMPONENT_PROPERTY_TERM_TABLES`, the
  validator derives its key set from it, and a guard test fails if any
  `_<holder>_PROPERTY_TERMS` table is missing from the registry.

- **`RoundTripEfficiencyValueShape` and `CapacityFadeValueShape`** targeted only the
  pre-0.37.1 classes, so the plausibility ranges silently stopped applying to
  records typed with the new ones. Both now target the new and the published IRI.

### Security

- **Dependabot backlog (web/)**: `postcss` bumped 8.4.39 → 8.5.16 and pinned
  via an npm `overrides` entry so Next.js's bundled copy (8.4.31) is forced to
  the same patched version — closes GHSA-qx2v-qp2m-jg93 (XSS via unescaped
  `</style>` in stringified CSS output) for both lockfile nodes. The Python
  lockfile audits clean (`pip-audit` over `uv export`, no known
  vulnerabilities). **Known remaining**: 14 advisories against `next@14.2.35`
  (DoS, cache-poisoning, XSS, SSRF, middleware-bypass families; e.g.
  GHSA-c4j6-fc7j-m34r, GHSA-36qx-fr4f-26g5, GHSA-q4gf-8mx6-v5v3) are only
  patched in Next >= 15.5.16 — the 14.x line is EOL with no backports, so the
  fix is a major upgrade (Next 15 + React 19 for App Router apps like this
  one), deliberately deferred to its own change rather than smuggled into a
  dependency sweep.

### Added

- **Role-based electrode holders — `working_electrode` / `counter_electrode`.**
  Maintainer ruling: do not use polarity in a half cell; use reference, working and
  counter electrode instead. Positive and negative describe the two sides of a
  *full* cell, and a half cell or a three-electrode cell has no such sides, so a
  cell-spec now carries a second electrode holder family selected by
  `cell_configuration`. The role holders are the same shape as the polarity ones —
  the inline `Electrode` (coating, current collector, tab, `property`, the
  `electrode_spec_id` seam) plus top-level `working_electrode_spec_id` /
  `counter_electrode_spec_id` siblings — so nothing about authoring an electrode
  changes except where it goes.

  They emit `hasWorkingElectrode` / `hasCounterElectrode`, typed `WorkingElectrode`
  and `CounterElectrode`. Under `half_cell` the counter electrode also carries
  `ReferenceElectrode`: a half cell has no third electrode, so its counter IS its
  reference (the `HalfCellDevice` axiom, and why the three role classes are
  non-disjoint upstream). It is stated as a second `@type` on the one node, never as
  a second relation to a second electrode. Under `three_electrode_cell` the record's
  separate `reference_electrode` field carries the reference and the counter
  electrode is typed `CounterElectrode` alone. Cell typing is untouched —
  `BatteryHalfCell` + `HalfCellDevice` and `ThreeElectrodeCellDevice` still come
  from `cell_configuration` — and so is composition typing: one shared builder emits
  the holder body for both families, because what an electrode is made of does not
  depend on the role it is given. `electrode_spec.polarity` also stays as it is:
  that is the *design's* intended full-cell side, derived from the kind, while roles
  are assigned at the cell level by the holder an electrode sits in.

  Mismatches are a save-time **warning**, never an error — the funnel stays
  tolerant and both families round-trip. Polarity holders on a stated half or
  three-electrode cell raise `semantic.electrode_role_expected`; role holders on a
  full cell (or an unstated configuration, which reads as one) raise
  `semantic.electrode_polarity_expected`; populating both families raises
  `semantic.electrode_holders_mixed`, which names the pair that fits the
  configuration. The six role terms are appended to the frozen v1 records context.

- **Test-protocol JSON-LD (readiness finding M5)**: `record_to_jsonld` now emits
  test-protocol records — the last record type it could not. The node is a
  `prov:Plan` / `schema:HowTo` that additionally types itself with the published
  characterisation-method class where the protocol's kind names one (GITT,
  pseudo-OCV, EIS, HPPC, cycling, rate capability, capacity check, formation),
  carries the descriptive method as a `hasTask` chain of typed EMMO process nodes,
  and stamps contributor/license/funding like every other record. The publication
  graph builder in `ws.py` had the only implementation; both callers now share one
  emitter in `battinfo.jsonld`, so a protocol published in a deposit and one
  exported standalone are the same graph. `ws.export()` writes protocols too.

- **`cell_spec.cell_configuration`**: optional `full_cell` | `half_cell` |
  `three_electrode_cell`, with no default. Absent still means unstated, which the
  emitter reads through the existing `reference_electrode` heuristic; a stated value
  wins in both directions, so `full_cell` suppresses the heuristic for a
  three-electrode full cell or a commercial cell under potential monitoring.
  `half_cell` types as `BatteryHalfCell` + `HalfCellDevice`, `three_electrode_cell`
  as `ThreeElectrodeCellDevice`. `reference_electrode` — permitted by the schema but
  previously unmodelled, so unauthorable and dropped on save — joins the model at the
  same time.

- **Material kind vocabulary top-up (0.2.0)**: six kinds added (`lto`, `lmo`,
  `hard_carbon`, `litfsi`, `lifsi`, `nmp`), taking the vocabulary to 38, and every
  kind now anchors to a `domain-chemical-substance` class — `silicon_graphite` and
  the four NMC ratios repoint onto the stoichiometric classes published in 0.15.0
  instead of sharing the generic `LithiumNickelManganeseCobaltOxide`.

- **External identity anchors on material kinds**: optional `wikidata_qid`,
  `inchikey`, `pubchem_cid`, `mp_id` and `cas_rn`. The three with a dereferenceable
  form emit as `skos:exactMatch` (Wikidata, PubChem, Materials Project), so a
  material joins those systems without a lookup table. Anchors are populated only
  where verified — an absent one means unverified, never guessed — and no InChIKeys
  are populated yet. `mp_id` denotes a representative ordered structure, so the
  solid-solution families carry none by design.

- **`Test.conditions`**: the `Test` model now carries the open, snake_case
  per-execution conditions map (temperature, voltage window, C-rate, frequency
  range, ...) that the test JSON Schema already defined but the model could not
  express, so conditions can be authored through the model and
  `Workspace.test(conditions=...)`. Values may be scalars, strings, or
  `{value, unit}` quantities; they round-trip through `to_record`/`from_record`
  and export to JSON-LD as `schema:PropertyValue` nodes under
  `schema:additionalProperty`.

- **EMMO label companion (`assets/vocab/emmo-labels.ttl`)**: a generated
  `skos:prefLabel` triple for every EMMO-family term the record emitters use
  (curated property classes, units, entity-map battery classes, quantity-node
  structure terms), produced by `scripts/gen_emmo_labels.py` from the same
  table the publication emitters use for inline contexts; drift-guarded by
  `tests/test_generated_reference.py`. Emitted quantity nodes and the
  `isDescriptionFor` physical individual now also carry an inline
  `skos:prefLabel` (the label already in hand), so exported RDF reads without
  dereferencing EMMO.

### Changed

- **The LinkML schema is the source of truth for the records context again.**
  `scripts/assemble_context.py --check` had been failing on ten keys, unnoticed,
  because its CI step ran `continue-on-error`. Every disputed key resolved in
  favour of the shipped context, so no published IRI changed; what changed is the
  `slot_uri:` declarations that produce them. Administrative provenance now
  declares the standard terms it has emitted since the vocabulary-policy pass
  (`source_type` -> `dcterms:type`, `source_url` -> `prov:hadPrimarySource`,
  `citation_doi` -> `bibo:doi`, `retrieved_at` -> `prov:generatedAtTime`,
  `workflow_version` -> `pav:version`); `source_file` drops its `slot_uri`
  entirely, because no standard vocabulary names the concept and the emitter never
  published it. `capacity_fade`, `power_density` and `specific_power` point at the
  `domain-electrochemistry` 0.36.0 classes rather than `battinfo:` mints. The
  generator learned three things the file already knew: the `bibo`/`pav`/`skos`
  prefixes (`skos` backs directly-emitted `skos:prefLabel` keys, so pruning it
  would silently delete every human label), `dcterms:created`/`modified` as
  `xsd:dateTime` (the emitter converts epochs to ISO-8601 before they become RDF),
  and no `"C"` unit symbol (in records `C` is only ever a C-rate, and a Coulomb
  term here shadows the correct mapping).

- **Regenerating `records.context.v1.json` only appends.** `gen_context.py`
  merges its source tables with `setdefault` on top of what is already published,
  so a source table can add a term but cannot rewrite one. A hand edit of v1 could,
  and so could `PRE_RELEASE_CORRECTIONS`, which every regeneration applied until
  0.8.0; terms were corrected in place that way, as [the erratum to section 11.1 of IDENTIFIER_POLICY.md](IDENTIFIER_POLICY.md#erratum-changes-made-in-place-before-080)
  lists. From 0.8.0 the table is closed and no longer applied, `gen_context.py` and
  a snapshot test refuse any change to a released term, and a new meaning needs a
  new term or a v2 context.

- **The records-context freshness check is a hard CI gate**, alongside a new one
  for the hosted v1 context.

- **Emitter convergence step 4 — `record_to_jsonld` adopts the canonical
  cell-spec shape**: `cell_spec_to_jsonld` now delegates to the shared
  canonical builder (`battinfo.transform.cell_spec_node.build_cell_spec_node`),
  so all three emitters (resolver artifact, Zenodo/local publication graph,
  `record_to_jsonld`) produce the identical spec node:
  `@type ["BatteryCellSpecification", "schema:CreativeWork"]`, the physical
  EMMO class stack under `isDescriptionFor` (chemistry/format/electrode bases
  via @type stacking, not literal predicates), quantities as an EMMO
  `hasProperty` array, and a dcterms/PROV provenance node. The SHACL
  plausibility shapes were retargeted from the old EMMO-IRI-predicate
  flattening (`sh:targetObjectsOf`) to the typed canonical quantity nodes
  (`sh:targetClass`); web gallery/showcase JSON-LD and all guide outputs are
  regenerated in the new shape.

- **Emitter convergence step 5 — the `battinfo:` purge (IDENTIFIER_POLICY
  section 14)**: `battinfo:` never carries domain semantics; every EMMO
  duplicate and administrative term is deleted or re-homed to standard
  vocabularies. Highlights: cell instances are `BatteryCell` +
  `schema:IndividualProduct` with `hasDescription`/`schema:isVariantOf` spec
  links, `schema:identifier` PropertyValue batch ids, `schema:expires`,
  `schema:workExample` datasets; tests use `schema:additionalType` /
  `schema:instrument` / `schema:measurementTechnique` / `schema:actionStatus`
  / `hasTestObject` / `dcterms:conformsTo` / `schema:result`; provenance is
  the same dcterms/PROV node everywhere; the legacy metadata-record path emits
  EMMO battery classes, EMMO `hasProperty` quantities, `schema:Dataset` and
  `dcterms:conformsTo` (its `hasMeasurement`/`hasBattery` keys are now
  human-layer context aliases for EMMO `hasProperty`/`isDescriptionFor`);
  conformance deviations use `dcterms:type` + `schema:object`; the records
  context re-homes provenance aliases to `dcterms:type` /
  `prov:hadPrimarySource` / `bibo:doi` / `prov:generatedAtTime` /
  `pav:version`. Back-compat: the package importer still reads the legacy
  `battinfo:` keys from previously published packages, and the legacy
  dataframe `battinfo:columns` attrs key is still read (preferred spelling is
  now `csvw:column`). The generated record-layer vocabulary
  (`assets/vocab/battinfo-records.ttl`) shrinks from 40 to 10 terms — exactly
  the placeholder terms awaiting upstream EMMO releases (step 6, gated), with
  zero local residue — and `scripts/gen_battinfo_vocab.py` is now an honest
  closed inventory that fails the build on any unaccounted `battinfo:` mint
  (including f-string mints, its previous blind spot). `battinfo.ttl` is
  annotated as the EMMO import/pin manifest pointing at the record-layer
  companions.

- **Equipment workspace UX + SkyRC MC3000 canonical example (Phase A)**:
  registering the machine your tests ran on is now a workspace one-liner.
  `ws.add("equipment", spec=..., serial_number=..., name=..., location=...,
  channels=N)` saves the equipment-spec into the workspace if it is new
  (`spec` accepts a canonical record dict, a path to one, or its IRI), then
  creates the physical-unit record and N channel records (N defaults to the
  spec's `channel_count`) through the same canonical `save_record` path the
  api uses. The call is idempotent: the equipment uid is minted
  deterministically from (spec uid, serial number), channel uids from
  (equipment uid, index). `ws.add("test", ..., channel=...)` attaches a test
  to a channel — by channel IRI, channel label, or `"unit/CHn"` — resolving
  among channels registered this session and channel records already saved
  on disk, and stamps `equipment_id` + `channel_id` into the saved test
  record; an unknown reference lists the channels it knows.
  `ws.template("equipment-spec", ...)` writes a fillable draft that
  `ws.load()` lifts to a strict-valid canonical record with a
  natural-key-deterministic IRI. The equipment-spec schema gains optional
  `supported_chemistries` (unique non-empty strings), and the placeholder
  Neware BTS-4000 examples are replaced by a real, purchasable device: the
  SkyRC MC3000 4-channel charger-analyzer, with its full datasheet as a
  quantitative property set. New how-to: `docs/howto/register-equipment.md`;
  new website showcase entry "Equipment + channels". NOTE: the registry
  needs a schema re-vendor after this merge (equipment-spec schema changed).

- **Equipment + channel entity families (IDENTIFIER_POLICY 6.1)**: three new
  record types describe where a test physically ran. `equipment-spec` (the
  model, e.g. "Neware BTS-4000 series") mints under the shared `spec/`
  namespace like every reusable description; `equipment` (the physical unit,
  "Cycler 1") mints under `equipment/`; `channel` (one channel of one unit)
  under `channel/`. Channels are instance-only — no channel-spec kind — with
  FLAT IRIs: containment is never encoded in the address (channel boards get
  re-homed), the parent link `equipment_id` lives in the record body, and
  channel uids are minted deterministically from (equipment uid, index) so
  registration is idempotent. Equipment category (cycler, glovebox, ...) is
  data (`equipment_class`), never a namespace segment, and battinfo mints no
  domain classes for it. New builders `create_equipment_spec` /
  `create_equipment` / `create_channel` on `battinfo.api`; `Test` records
  gain optional `equipment_id` / `channel_id` links (`instrument` untouched);
  schemas, canonical examples, and the web validator all learn the three
  kinds.

### Changed

- **Namespace consolidation (IDENTIFIER_POLICY 6.1)**: every reusable
  description now mints under the shared `spec/` namespace — material,
  electrode, separator, electrolyte, current-collector, and housing specs
  join cell and test specs there. The namespace segment encodes exactly one
  distinction (description vs concrete thing); type lives in `@type`, and
  the generic segment has already survived three type renames that per-type
  segments would not have. Instance kinds keep their nouns (`cell/`,
  `material/`, `electrode/`, ...). Superseded `*-spec/` IRIs remain accepted
  everywhere as input (builders, references, schemas) and become permanent
  resolver aliases — nothing ever minted breaks. New import-time guard:
  reserved segments (`id`, `ontology`, `vocab`, `doc`, `context`,
  `resolver`, `twin`, `w3id`) can never become entity namespaces.


### Fixed

- **Bare string assigned to a `str | list[str]` field no longer explodes into
  characters (M2)**: `spec.specification_comment = "R2032"` used to serialise as
  `["R","2","0","3","2"]` and pass strict validation; `dataset.same_as =
  "https://doi.org/..."` produced one `not a 'uri'` error per character. A
  shared `_StrList` coercion (BeforeValidator + a `BundleJsonModel.__setattr__`
  guard) now wraps a bare string as `[value]` at construction and on assignment
  across every such field (CellSpec, Cell, TestSpec, Test, Dataset, Artifact).
- **Model enums now fail at construction, not late at `ws.save()` (M1)**: the
  `Step`, `Termination`, `Test`, conformance (`Conformance`/`Deviation`) and
  `Artifact` models validate their controlled vocabularies where a value is
  authored, with an error naming the valid values, and are drift-guarded against
  the save-time JSON Schemas. Previously `Step(mode="discharge")`,
  `Conformance(status="non_conformant")`, and others constructed fine but were
  rejected only at save. Affected fields: `Step.mode`, `Step.direction`,
  `Termination.quantity`, `Termination.direction`, `Test.status`,
  `Conformance.status`, `Deviation.category`, `Artifact.role`.
- **The site's own /docs quickstart crashed verbatim** (`cell_format=`, which
  `CellSpec` rejects) — fixed, and the snippet drift suite now EXECUTES every
  self-contained Python snippet on the site, so a non-running example fails CI.
- **battinfo.org's /docs page** links the six tutorial notebooks one by one
  (with current titles) instead of one folder listing; the dead
  web-validator-plan link and the "live converter" over-claim are gone.


### Fixed

- **The brand wordmark is now outlined vector paths.** The lockups are loaded
  via `<img>` tags (docs navbar, web navbar, README), and SVGs inside `<img>`
  cannot load webfonts — so "BattINFO" rendered in whatever fallback font the
  viewer's OS provided. The wordmark glyphs are now real Plus Jakarta Sans
  ExtraBold outlines (generated by `brand/tools/outline_wordmark.py`; the
  OFL-licensed font ships in `brand/assets/fonts/`). The README now uses the
  SVGs directly; the stale PNG renders are gone.


### Changed

- **Reference and Concepts sections restructured** (pass-2 review): Reference
  is now facts-only (Python API overview → generated API / property & unit /
  CLI / schema references → validation contract); Concepts tells a story
  (big picture → the spec-and-instance record model from materials up → the
  contracts). "Workspace authoring" and "How to read a published record"
  moved to How-to guides, where they belong.
- New **Identifiers & PURLs** concepts page: the IRI anatomy, the three
  promises (opaque / stable / deterministic-from-identity), the Crockford
  Base32 UID, the namespace map, and why w3id.org.
- New generated **Property & unit reference** (every curated property key
  and unit symbol, each linked to its EMMO/QUDT IRI) — produced from the curated
  mapping tables and drift-checked like the other generated references.
- Terminology: the five record types are "record classes" everywhere (the
  word "models" appeared only in docs); the homepage Python example used
  `cell_format=`, which `CellSpec` rejects — now `format=`, matching what the
  class accepts (the JSON record key stays `cell_format`; data contract
  unchanged).


### Changed

- **battinfo.org/examples is now "Describe your thing"**: nine entries —
  material, electrode, electrolyte, separator, cell spec, cell, test spec,
  test, dataset — each showing real authoring code next to the record it
  produces. The snippets live in `scripts/gen_web_examples.py`, are executed
  at generation time (so every example on the site is guaranteed to run), and
  are drift-checked in CI. The record → JSON-LD pairs remain as an "under the
  hood" section with their Playground links.
- **battinfo.org/properties is now a pointer** to the documentation's
  generated property & unit reference (reference material belongs in the
  docs); the in-browser explorer, its vendored data, and its CI sync step are
  removed. `battinfo properties show` remains the terminal equivalent.
- **New battinfo.org/about page**: mission, history (ontology → implementation
  layer), and the ecosystem (EMMO domain-battery, Battery Genome,
  battinfo-records, BIG-MAP, Battery Data Alliance). Nav gains About.


### Changed

- **The tutorials tell one story on the modern API.** Tutorial 3 (linked
  records) is rewritten on `battinfo.workspace()` — cells, a draft-file test
  spec with PyBaMM steps, a test with data, save, validation, a publication
  preview, and guarded publishing; the deprecated engine no longer appears in
  any notebook. Tutorial 2 sheds the material-level walkthrough that
  duplicated Tutorial 5 step-for-step and instead teaches the
  spec-and-instance model for materials (salts as `material(...)`, lifting
  components to standalone material specs). Tutorial 5 gains that lifting as
  a step of its own and now publishes the descriptor record directly.
- **Notebook bootstrap is two lines.** Notebooks run from their own folder
  (as nbmake/nbconvert always did) and write to a gitignored
  `docs/guides/_scratch/` directory — the cwd-detection/chdir preamble and
  `.battinfo/notebooks/` are gone.
- **Docs follow Diátaxis.** "Guides" are now *Tutorials* (learning-oriented,
  ordered, with a what-you-learn/time table); *How-to guides* state that they
  are task recipes; the landing page links the four quadrants explicitly.
  `getting-started` and `python-api` are rewritten around `workspace()` and
  the models (the engine appears only as an "advanced: internal" note), and
  the test-protocol semantic-depth essay moved from Tutorial 3 into the
  `test-specs` explanation page.
- `ws.convert()` without the BDF converter now points at
  `pip install "battinfo[processing]"`; README/QUICKSTART/getting-started
  document the extras.

### Fixed

- **`ws.preview_jsonld()` crashed on any workspace whose cells carry a
  production date**: records store `manufactured_at` as a Unix timestamp, but
  the publication assembler assumed a string (`AttributeError: 'int' object
  has no attribute 'strip'`). Timestamps now become UTC `xsd:date` values.
- **The gold-standard JSON-LD check rejected the library's own test-spec
  method graphs** (8 errors for `IterativeWorkflow`, `VoltageHold`,
  `Duration`, ...): the validator's allowed term set now includes the
  test-method vocabulary the emitter draws from the bundled context, with a
  can't-drift regression test.
- Two self-contradicting docstrings: `ws.add`'s example used
  `production_date="2026-01"` (a value it rejects — full dates required) and
  `construction()` suggested `layering="jelly-roll"` (not in the schema enum).


### Fixed

- **Unit mappings corrected at the source** (`unit_map.curated.json` + packaged copy):
  `°C`/`degC` now map to the unit `emmo:DegreeCelsius` (they pointed at the *quantity*
  `CelsiusTemperature`), and `W/kg` to `emmo:WattPerKilogram` (was a QUDT fallback).
  `W/L` and the percent symbols are unchanged pending ontology confirmation —
  `WattPerLitre` and a bare `Percent` unit do not exist in the bundled EMMO context.
- **The brand wordmark renders at its intended size**: the logo lockups' `<text>` carried
  a `.wm` class that was never defined anywhere, so "BattINFO" fell back to browser-default
  16 px inside a 470×112 canvas. The lockups now carry explicit type attributes; docs and
  website copies updated.


### Changed (installation — heavy dependencies became extras)

- **`pip install battinfo` is lean now**: core depends only on pydantic, typer, rich,
  jsonschema, rdflib, and pyld. Tabular file reading (pandas/pyarrow/openpyxl) moved to
  the **`[tabular]`** extra and RO-Crate output (rocrate) to **`[publish]`** —
  `pip install battinfo[tabular,publish]` restores everything. Features that need a
  missing extra raise a teaching error naming the exact install command; graceful
  optional uses (metadata enrichment) keep degrading gracefully.
- Cold import is ~0.5 s (from ~2.9 s pre-split): pyld/requests, rdflib, and jsonschema
  now load on first use, not at import.
- `battinfo.ws` is fully type-checked — the long-standing mypy exclusion (146 errors,
  mostly the `list` method shadowing the builtin in annotations) is burned down and
  removed.


### Changed (internal structure — no API change)

- **`battinfo.api` is now a package** split along its natural seams (templates,
  staging/submission, registry client, record store, resolver, components, index)
  behind a facade that re-exports the entire previous surface — every
  `from battinfo.api import X` that worked before still works. Shared helpers that
  had been copy-pasted across up to 8 modules (`_as_path`, `_now_iso`, `_sha256`,
  citation/DOI parsing) now live in `battinfo._util`, and the EMMO instrument map
  duplicated between api and publication has one home (`battinfo._emmo_instruments`).
  Cold import dropped from ~2.8 s to ~0.9 s as a side effect.


### Changed (curated namespace — one workspace)

- **The top level is now a curated ~34-name surface** (`battinfo.__all__`): the record
  models, `workspace()`, publish/save/query/validate, and `record_to_jsonld`. The other
  ~160 names remain importable from the top level for one release with a
  `DeprecationWarning` pointing at their home module (`battinfo.api`,
  `battinfo.interop`, `battinfo.metadata`, …); a guard test keeps the curated list from
  growing by accident.
- **There is one workspace.** `battinfo.workspace()` is the workspace; the object-graph
  engine is an internal (`battinfo._workspace`) and the top-level `Workspace` name is
  deprecated with a pointer. Legacy aliases (`TestProtocol`, `BatteryCell`,
  `BatteryCellSpecification`) moved to warning shims.


### Changed (breaking-with-shims — naming)

- **The record classes use one consistent short scheme:** `CellSpec`, `Cell`,
  `TestSpec`, `Test`, `Dataset`. `CellSpecification` and `CellInstance` remain
  importable everywhere they worked before — as silent aliases from `battinfo.bundle`
  and as one-release `DeprecationWarning` shims at the package level. The JSON record
  keys (`cell_spec`, `cell_instance`), IRIs, and schemas are unchanged: this renames
  the Python surface, not the data contract.
- `properties=` is the taught keyword for spec properties everywhere (docs, guides,
  workspace engine); `specs=` stays accepted as a quiet alias.
- CLI: `test-spec` is the command name (`battinfo query|save|template test-spec`);
  `test-protocol` still works as a hidden alias for one release.
- Committed guide-notebook outputs are scrubbed of machine-local paths
  (`scripts/execute_guides.py` executes + scrubs; a hygiene test keeps it that way).

### Added

- **Generated reference documentation** that cannot rot: the full CLI reference is
  generated from the typer app (`docs/pages/cli-reference.md`), the schema reference
  from the canonical JSON Schemas, and a curated API reference renders the pydantic
  models' field descriptions via autodoc-pydantic — each with a freshness test that
  fails when the committed page drifts from the code. Plus a new
  [infrastructure contract](docs/pages/contract.md) page for downstream builders.
- **Versioned documentation deploys**: pushes to main publish to `dev/`, release tags
  to `vX.Y.Z/` + `stable/` on GitHub Pages, with a version switcher in the theme and
  a root redirect (enable Pages from the gh-pages branch to activate).

- **Guide 06 — "Publish your first dataset"**: the end-to-end tutorial from a raw
  Neware CSV (a truncated sample, packaged as `battinfo/data/samples/neware-sample.csv`) to validated,
  linked records and the guarded publish step — every cell executes in CI. Plus a
  new how-to gallery (`docs/howto/`): bulk ingest, fixing the five classic
  validation errors, resuming an interrupted submission, funding/ORCID tagging;
  the runnable pages execute under the doc-snippet CI harness.

### Fixed

- **A new `CellSpecification` passed to `ws.add("cell", spec=...)` now joins the
  save set** — previously it was left as an orphan: the instances referenced a spec
  that never got saved, and `ws.save()` failed with an obscure cell_spec_id error.
  Its IRI is minted at save like any authored spec.

- **Organization schema field `sameAs` renamed to `same_as`** — the one property the
  snake_case migration missed. The alias layer and the JSON-LD emitter already treated
  `same_as` as canonical; the schema (and two camelCase example records) now agree.
  Downstream note: the registry's vendored schemas need a re-vendor + pin bump.
- **The `ws.quickstart()` recipe runs again end to end.** `ws.add("cell", spec=<search
  hit>)` crashed with "Unknown field(s): _canonical_id=, type=" — a search hit carries
  index metadata, not authoring fields, and the stricter unknown-kwarg check (correctly)
  refused it. Hits are now resolved through the referenced-spec path, reusing the
  existing IRI; a plain-string `spec=` gets a one-line fix-it error
  (`spec = ws.search(...)[0]`). A new offline test executes the whole taught sequence
  (convert → search → add cell → add test → save) in CI so this seam cannot rot.
- **`ws` no longer crashes legacy Windows consoles.** User-facing prints carried `→` and
  `⚠️`, which raise `UnicodeEncodeError` on cp1252/cp437 stdout — `ws.convert()` died
  *after* a successful conversion. All printed strings are ASCII now, and a test forbids
  non-ASCII in ws.py print calls.

### Changed

- **`save_*` minting is now idempotent** (beta-hardening 3.3): a record saved without an
  `id`/`uid` mints its IRI deterministically from its natural identity key, using the same
  seeds as the workspace finalizers — so the api and workspace paths mint identical IRIs
  for identical identities, and re-running an identical ingest is a no-op
  (`status: exists`/`updated` with `content_changed: False`) instead of a duplicate corpus.
  Natural keys: cell-spec = manufacturer::model::format::chemistry::size_code;
  cell = cell_spec_id::serial::batch::name; test-spec = kind::name::version;
  test = cell::kind::protocol::name; dataset = cell::test::locator::name. A record with no
  distinguishing identity (e.g. a cell instance with no serial/batch/name) still mints a
  random IRI, so distinct anonymous records never silently dedup.

### Deprecated

- The retired `*Input` names import again as **deprecation shims** for one release:
  `CellSpecificationInput`, `CellInstanceInput`, `TestInput`, `DatasetInput`,
  `TestSpecInput`, `TestProtocolInput` resolve to their models with a
  `DeprecationWarning` naming the replacement (PEP 562), so downstream pinners get a
  migration message instead of an `ImportError`. The legacy keyword form
  `publish(cell_spec=..., ...)` also warns — call `publish_publication_package(...)`
  explicitly. The deprecation policy is now written down in CONTRIBUTING.md, and
  RELEASING.md gains a "sweep expiring deprecations" step.
- The `battinfo.publish` **submodule** moved to `battinfo._publish`, ending the
  function/module shadowing where importing the submodule silently rebound the
  `battinfo.publish` attribute from the function to the module. The documented
  surface (`from battinfo import publish`, `PublishResult`) is unchanged.

### Added

- **`ws.submit()` is resumable** (beta-hardening 3.5): every outcome is journaled to
  `.battinfo/submit-journal.jsonl` as it happens, and a record whose identical payload
  already succeeded in a previous run is skipped (`status: skipped_journal`) instead of
  re-POSTed — resuming an interrupted bulk submission re-sends only what is missing.
  Failed records are journaled but retried on resume; changed content re-submits.
  `ws.submit(resume=False)` bypasses the journal. (Transient-failure retry with
  exponential backoff already ships in `submit_publication_package`; HTTP connection
  pooling is deliberately deferred — stdlib-only HTTP, and the planned registry bulk
  endpoint is the right fix for per-request overhead.)
- **`battinfo.bulk_save_session(source_root)`** — a context manager that makes bulk
  ingests fast: the id→path map is scanned once per entity type instead of per save,
  every save keeps it current (so records saved in the batch resolve as references for
  later records), and the per-file fsync is skipped because a bulk batch is re-runnable.
  Measured on the 400-record benchmark (`scripts/bench_bulk_save.py`): 18 → 385
  records/s (21×); a 10k-record ingest completes in under half a minute.
  `Workspace.save()` and `save_batch` (Python + CLI) use it automatically.
- **Every emitted record's provenance block now carries `battinfo_version`** — the version
  of the battinfo library that wrote the record — so records are forensically attributable
  to a build. The stamp is applied at emission (model `to_record()` and the direct api.py
  record builders); an explicitly set value is preserved, so re-serialising another build's
  record does not falsify its origin. All record schemas (packaged and `assets/` sources,
  plus the cell-spec profile fragment) allow the new optional field. Downstream note: the
  registry's vendored schemas need a re-vendor + pin bump when this ships.
- `battinfo.AuthoringWorkspace` is exported by name (previously reachable only via the
  `battinfo.workspace(...)` factory); its docstring now points at the correct engine class.
  A new [Workspace authoring](docs/workspace-authoring.md) doc page mirrors
  `ws.quickstart()`, and QUICKSTART/README carry a "Which surface do I use?" table mapping
  the three entry points (authoring workspace, models + `publish`, `battinfo.Workspace`
  object-graph engine). The internal `WorkspaceManifest` in `workspace_state.py` is renamed
  `WorkspaceStateManifest`, ending the name clash with `local_workspace.WorkspaceManifest`.
- Every field of the five authoring models (`CellSpecification`, `CellInstance`, `Test`,
  `TestSpec`, `Dataset`) and `ProvenanceInfo` now carries a `Field(description=...)`,
  surfacing in `help()`, IDE hover, and `.model_json_schema()`. Descriptions note the flat
  authoring aliases (e.g. `title=` for `Dataset.name`, `kind=` for `test_type`). A test
  gate keeps new fields from shipping undocumented.

### Changed (interop sharp edges)

- `import_discovery_eln` accepts real `.eln` exports (ZIP archives wrapping the crate),
  not just an unpacked crate directory or a bare `ro-crate-metadata.json`.
- Importer JSON parse/read errors now name the offending file (shared
  `load_json_source` across the BDC, BPX, converter, discovery, and protocol importers).
- The aurora-unicycler importer surfaces a present-but-unparseable numeric field as a
  warning on the imported test spec instead of silently ignoring it.
- Batch imports that produce zero records from a real source say so in the package
  warnings instead of returning an empty result silently.

### Changed (validation errors aggregate and teach)

- Save/publish validation failures now report **every** error in one message instead of
  only the first, so a record with three problems is fixed in one pass, not three.
- Canonical record paths in error messages translate back to the authoring vocabulary
  (`cell_spec.cell_format` → `format=`, missing `provenance.source_type` → `source_type=`).
- Quantity-shape errors include a copy-pasteable example
  (`{"nominal_capacity": {"value": 0.0, "unit": "Ah"}}`) and point at
  `battinfo properties show <name>` for the accepted units.
- A misspelled keyword argument on any of the five record models now raises a `TypeError`
  with a did-you-mean (`manufacture=` → "did you mean `manufacturer=`?") covering fields,
  aliases, and all spec property names, instead of a bare pydantic extra-field error.

### Changed (nothing accepted is silently dropped)

- `specs=` must be a mapping of property name → value; a list or scalar now raises a
  `TypeError` showing the expected shape (it used to be discarded without a word).
- Provenance kwargs accepted at construction (`source_name=`, `file_hash=`, `curated_by=`,
  `workflow_version=`, provenance `comment`) are now emitted by every record type's
  serializer and read back by `from_record` — previously four of the five serializers
  silently omitted them. All record schemas (assets + packaged copies) accept the full
  provenance field set; each schema's `required` list is unchanged. **Registry note:** the
  vendored schemas in battinfo-registry must be re-synced before records carrying the new
  optional fields will pass its gate.
- Passing a cell/cell-spec object positionally together with a conflicting `cell_id=`/
  `cell_spec_id=` kwarg now raises naming both ids; with a matching id the object is kept
  (it used to be silently discarded whenever the id kwarg was present).

### Changed (record format)

- Every emitted record now carries `schema_version: "0.2.0"`, stamped from a single
  `battinfo.bundle.SCHEMA_VERSION` constant used by the pydantic models, the dict-path
  record builders, and the interop importers. This deliberately supersedes **both** prior
  values: the original `"0.1.0"` (dict-path cell spec/material/component records) and the
  `"1.0.0"` that model-path records had silently picked up during the input-model
  consolidation. Reading a record preserves its stored version; only newly emitted records
  get the new stamp. Downstream consumers should accept `0.1.0`, `1.0.0`, and `0.2.0`.

### Changed (stop fabricating provenance and URLs)

- Records no longer invent `source_file: "manual.json"`: the optional provenance
  `source_file` is now absent unless you (or a real source path) provided it. The CLI
  `--source-file` options default to unset accordingly.
- Serializing a dataset without any URL now raises an actionable error naming
  `access_url` instead of emitting a fabricated `https://example.org/dataset/...`
  placeholder (the schema requires `dcat:accessURL`; a provenance `source_url` also
  satisfies it, and workspace/publication flows still derive it from the dataset path).
  Synthesized distributions likewise reuse real URLs only. Flow-specific handling:
  - the Zenodo package flow stamps the documented `https://zenodo.org/records/ZENODO_RECORD_ID`
    placeholder that `patch_zenodo_urls()` rewrites after upload (the old example.org
    fallback was never patched, publishing fake URLs in harvested bundles);
  - the tolerant BDC importer falls back source_urls → download_urls → a truthful
    `urn:battery-data-commons:record:{id}` catalog URN (with a warning);
  - the Discovery .eln importer uses the dataset's real archive URL;
  - `template_dataset()` exposes `access_url` as a visible replace-me example parameter.
- `source_type` remains schema-required, so save paths still apply the documented
  category defaults (cell spec: `datasheet`, instance/test/ws-dataset: `measurement`,
  dataset dict-path: `other`, test spec: `manual`) when unset — these are deliberate,
  documented defaults, no longer accompanied by a fake source file.

### Changed (breaking — authoring API)

- The per-record-type input classes are retired: the pydantic models are now both the
  canonical source of truth **and** the authoring input. Construct the model directly with the
  same field names you passed before and hand it to the matching `save_*` function.
  - `CellSpecificationInput` → `CellSpecification`
  - `CellInstanceInput` → `CellInstance`
  - `TestInput` → `Test`
  - `DatasetInput` → `Dataset`
  - `TestSpecInput` (and the `TestProtocolInput` alias) → `TestSpec`
- Each model accepts the flat authoring shape directly (e.g. `model_name`, `notes`,
  `source_type`, PyBaMM-style `experiment=[...]`) and normalizes it internally, so most call
  sites change only the class name.

### Added

- A dataset can now relate to multiple cells and tests via `related_cell_ids` /
  `related_test_ids` (previously a single cell/test reference silently dropped the extras).
- Test-spec artifacts are validated as structured `Artifact` objects on save (previously passed
  through unchecked), so a malformed artifact fails fast.

### Fixed

- Dataset `creators`/`funders`/`publisher` entries now preserve `orcid` and classify agents
  carrying an ORCID or given/family name as `Person` (the retired hand-builder passed these
  dicts through verbatim; the model's canonicalizer was silently dropping the ORCID and
  defaulting people to `Organization`).
- `CellInstance.expires_at` is converted to a Unix timestamp at save time, exactly like
  `manufactured_at` (ISO strings previously reached stored records unconverted).
- Provenance `retrieved_at` now accepts ISO datetime strings on every record builder (only the
  test-spec builder converted them before), preserves epoch zero, and raises on an unparseable
  value instead of silently substituting the current time.
- A flat string `citation=` kwarg on `Dataset` is routed to provenance even when an explicit
  `source=` is also given (it previously leaked into the bibliographic `citations` list); an
  already-set `source.citation` wins. List/dict citation values remain bibliographic.
- Timezone-naive timestamps (a bare ISO date such as `"2022-01-15"`, or a time with no offset)
  are now anchored to UTC before conversion. Saved record timestamps
  (`manufactured_at` / `started_at` / `ended_at` / `created_at`) were previously interpreted in
  the authoring machine's local timezone, making the same input non-reproducible across machines;
  an explicit offset is still respected.
- Datasets always emit the schema-required `access_url` (falling back to the provenance URL, then
  a stable id-derived value), so a dataset built directly from the model can no longer serialize
  into a schema-invalid record.

### Fixed

- **Schema/model parity is now swept, not discovered.** `Test.conditions` (#329)
  and `reference_electrode` (#334) were the same bug found twice: a property the
  JSON schema defines that the model cannot express, or accepts and drops on save.
  `tests/test_schema_model_parity.py` walks all 362 properties of all 21 record
  types and fails on either shape, with an allowlist that carries a reason per
  entry and a companion test that fails when a listed gap is quietly closed. The
  sweep found no new silent-loss bugs, and 22 further schema properties with no
  authoring path: the EU Battery Regulation passport fields
  (`hazardous_substances`, `battery_status`, `dpp_status`, `service_start_date`,
  ...), a few schema.org descriptive slots, and `TestSpec.conditions`, which is
  typed `dict[str, Quantity]` and so cannot hold the textual conditions the schema
  permits (readiness finding M4, still open).

## [0.7.0] — 2026-06-19

This version was never tagged or uploaded to PyPI; 0.8.0 is the first PyPI release.

First publication of the `battinfo` **Python package** (library + CLI) to PyPI.
The package, CLI, and OWL application ontology now share a single version line,
continued from the prior ontology releases (… 0.5.0, 0.6.0 → **0.7.0**).

### Packaging & release

- First PyPI release of `battinfo` (`pip install battinfo`); requires Python 3.11+.
- Unified the package and ontology on one version; `battinfo.ttl` `owl:versionIRI`/`owl:versionInfo` bumped to 0.7.0.
- Single-sourced the version from `battinfo.__version__` (pyproject `dynamic`), so it can no longer drift across files.
- Added a PyPI trusted-publishing (OIDC) release workflow, `RELEASING.md`, and a `twine check` step in CI.
- Redesigned CI into a publication-grade suite (lint/type, matrix tests, packaging, security/pip-audit + CodeQL, docs build) with the test suite as a pre-publish gate.

### Reliability

- JSON-LD validation, URDNA2015 normalization, and RDF materialization now run **fully offline**. The EMMO domain-battery and battinfo records contexts are resolved from bundled copies for **both** rdflib and PyLD (previously only PyLD/URDNA2015 used the local EMMO copy, and rdflib still fetched contexts over the network). Publishing or validating a record no longer requires a live network connection.
- The test suite is socket-blocked (`pytest-socket`) to enforce offline operation; this also cut test wall-clock roughly 6× by removing context-fetch timeouts.

### Ontology

- Upgraded EMMO dependency pins: domain-battery 0.18.8 → **0.19.0** (introduces `BatterySpecification` class hierarchy)
- Bundled EMMO context patched with 6 new 0.19.0 terms: `BatterySpecification`, `BatteryCellSpecification`, `BatteryModuleSpecification`, `BatteryPackSpecification`, `BatterySystemSpecification`, `BatterySystem`

### Semantic type migration (breaking change for downstream JSON-LD consumers)

- **Cell-type records** (`@type`): replaced EMMO physical stacking + `schema:ProductModel` with `BatteryCellSpecification` (domain-battery 0.19.0 term; subclass of `emmo:Description`)
  - EMMO physical type stacking (format + chemistry + electrode basis) moved to an `isDescriptionFor` anonymous node on the specification
  - `schema:category` and `schema:material` removed (semantically incorrect on an information entity)
- **Cell-instance records**: removed `schema:IndividualProduct`; added `hasDescription` (EMMO) alongside retained `schema:isVariantOf` (schema.org) for backward compatibility
- `bundle.py` bundle loader updated to detect both old (`schema:CreativeWork`) and new (`BatteryCellSpecification` with `schema:about`) cell-specification node formats, and to read `hasDescription` or `schema:isVariantOf` for the cell-type back-reference

### Previous entries (domain-battery 0.18.7 → 0.18.8 cycle)

- Upgraded EMMO dependency pins: domain-battery 0.18.7 → **0.18.8**, domain-electrochemistry 0.33.0 → **0.34.0**
- Bundled EMMO domain-battery context refreshed (4,900+ terms; enables offline JSON-LD processing)
- Added `.tools/quality/check_emmo_versions.py` — reports whether `owl:imports` IRIs in `battinfo.ttl` match the latest upstream releases

### Semantic mapping

- `property_map.curated.json` expanded from 38 → 47 curated entries; version bumped to 0.3.0
  - New: `NominalEnergy`, `typical_energy` (legacy alias → NominalEnergy), `CalendarLife`, `InitialCoulombicEfficiency`, `DCInternalResistance`, `ACInternalResistance`, `SelfDischargeRate`, `StateOfHealth`
  - All IRIs verified against domain-battery 0.18.8 and domain-electrochemistry 0.34.0
- `entity_type_map.json` updated; version bumped to 0.2.0
  - Added chemistry: `na-ion` → `SodiumIonBattery`
  - Added negative electrode: `silicon-graphite` → `SiliconGraphiteElectrode`, `hard-carbon` → `HardCarbonElectrode`
  - Fixed `lco` battery class: was `LithiumIonBattery` (generic), now `LithiumIonCobaltOxideBattery`
  - Fixed `nca`: dropped unresolvable `node_type` reference to non-existent `LithiumNickelCobaltAluminiumOxideElectrode`

### JSON-LD / RDF correctness

- **Resolver JSON-LD** (`_resolver_jsonld`): removed all undefined `battinfo:` terms
  - Cell-type `@type` now uses full EMMO stacking (format + chemistry + electrode basis) plus `schema:ProductModel`
  - Replaced `battinfo:chemistry` / `battinfo:format` with EMMO `@type` stacking; information is now in the type graph, not as bare string predicates
  - Replaced `battinfo:sizeCode` → `schema:size`
  - Cell instance: `battinfo:BatteryCellInstance` → `["BatteryCell", "schema:IndividualProduct"]`; `battinfo:typeId` → `schema:isVariantOf`; `battinfo:serialNumber` → `schema:serialNumber`; `battinfo:hasDataset` → `schema:workExample`
  - Test protocol: `battinfo:BatteryTestProtocol` → `["BatteryTest", "schema:HowTo"]`; `battinfo:testKind` → `schema:category`
  - Test: `battinfo:BatteryCellTest` → `BatteryTest`; `battinfo:aboutCell` → `schema:object`; `battinfo:usesTestProtocol` → `schema:instrument`; `battinfo:hasDataset` → `schema:result`
  - Dataset: `battinfo:aboutCell` / `battinfo:aboutTest` → `schema:about`
- **Descriptor JSON-LD**: removed `schema:valueReference` misuse; each ConventionalProperty node now follows the canonical EMMO single-value pattern
- **Descriptor JSON-LD**: fixed null `@id` bug — when a specification dict has no `id` field, `@id` was silently set to `null`, causing URDNA2015 normalization failures; `@id` is now only emitted when the value is non-null
- **Cell instance `@type`**: now always carries both `BatteryCell` (EMMO scientific type) and `schema:IndividualProduct` (schema.org product type)
- **URDNA2015**: offline EMMO context fallback wired — JSON-LD normalization no longer requires a live network connection
- **rdflib DeprecationWarning**: internal rdflib 7.x warnings no longer surface as false JSON-LD parse errors under `-W error`
- **`publication.py` `PROPERTY_TYPE_MAP`**: `battinfo:RatedEnergy` corrected to `RatedEnergy` (EMMO term); `battinfo:TypicalEnergy` replaced by `NominalEnergy`; added `nominal_energy` entry

### Schemas

- `cell-canonical.schema.json` SpecSet: added `calendar_life`, `nominal_energy`, `dc_internal_resistance`, `ac_internal_resistance`, `self_discharge_rate`, `initial_coulombic_efficiency`, `state_of_health`

### Python API

- `authoring.py`: full rewrite with docstrings on all 8 exported functions (`properties`, `construction`, `source`, `material`, `bom`, `electrode`, `electrolyte_recipe`, `separator_spec`, `cell_description`)
- Dead code removed: `CORE_PROPERTY_PREDICATES` dict and `_property_predicate()` function in `json_to_jsonld.py` (never called)
- `publish()` high-level API: `destination="local"`, `destination="registry"`, `destination="battery-genome"` paths implemented and tested
- `publish_record()` / `save_record()` low-level API: dry-run, upsert, and duplicate-policy modes tested
- Added `py.typed` marker (PEP 561)

### Validation

- Publication validation: `schema:about` reference check now correctly scoped to `@graph` publication packages only; standalone resolver documents may carry cross-document references without triggering a false `reference_missing_node` error

### Tests

- Added `tests/test_authoring.py`: 50 tests covering all `battinfo.authoring` exported functions
- Added entity type mapping tests in `test_mapping_governance.py`: na-ion, LCO, NCA (no node_type), silicon-graphite, hard-carbon
- `test_publish.py` expanded: resolver JSON-LD correctness, `schema:valueReference` absence, cell instance dual `@type`, `publish()` local/registry/battery-genome destinations, `save_record()` lifecycle
- Suite total at release: 938 tests, all passing on Python 3.11/3.12 (Linux + Windows)

---

## [0.1.0-alpha] — 2026-03-01

Initial internal pre-release. Core cell-descriptor validation, mapping, and publication workflows.
