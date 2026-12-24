# Identifiers & PURLs

Every BattINFO record has one canonical identifier — an IRI of the form:

```text
https://w3id.org/battinfo/id/1001/<namespace>/<uid>
└──────┬───────┘ └──┬───┘ └──┬──┘ └────┬────┘ └─┬─┘
   PURL host     project publisher  record    16-char UID
                          prefix   namespace  (Crockford Base32)
```

1001 is the prefix of Battery Genome, under which BattINFO mints new records. Records minted before 0.8.0 have the older form without the prefix, `https://w3id.org/battinfo/<namespace>/<uid>`, and keep it, as does every record of a workspace created before 0.8.0. The two forms of one namespace and uid name one record.

A new workspace can describe a record that already exists in the older form, such as a published cell spec: the uid is the same, only the form differs. Before `ws.submit()`, `ws.zenodo()` or `ws.publish()` sends anything, each IRI minted under `/id/1001/` is looked up in the registry, and one the registry holds in the older form is adopted: every record that names it is rewritten to that form and saved, and the call lists what it adopted. A record the registry holds as superseded or withdrawn is not adopted: the call stops before anything is changed and names what replaced it. Refer to the replacement, or, if the record is new, give it identifying fields of its own. If the registry cannot be reached, the call stops and names the IRIs it could not check; pass `allow_unchecked_iris=True` to go on without the check.

Example of an existing record, in the older form: `https://w3id.org/battinfo/spec/pge5-wer6-2q82-v9k0`

## The three promises

- **Opaque** — the IRI carries no embedded meaning: no manufacturer names, no
  dates, no chemistry codes. Anything meaningful would eventually be wrong
  (products get renamed, records get corrected), and identifiers must outlive
  every such change.
- **Stable** — once minted, an IRI never changes and is never reused. It is
  safe to cite in a paper, store in a database, or print on a label.
- **Deterministic where it matters** — BattINFO mints an IRI on your machine, when the record is saved, from the record's identity, so re-saving the same records is an update, never a duplicate (`tests/test_idempotent_minting.py` guards this). The registry mints one only for a submission that carries none. Free text in an identity (a manufacturer, model, name, serial number or batch) is normalised first: surrounding and repeated whitespace, a no-break space and a decomposed accent do not change an IRI, but case does. A cell spec's chemistry counts by its vocabulary key, so `Li-ion` and `li-ion` give one cell spec. A material spec lifted out of a cell spec is minted from its manufacturer, product, grade and kind, as `ws.add("material_spec", ...)` mints it, so the same material lifts to the same spec IRI across cells, and one material from two suppliers to two. A test names one run: it is minted from its cell, its kind, its protocol (the protocol's IRI whenever it has one) and the location of its first data file, or a start time you pass for a test without data (`ws.add("test", ..., started_at=...)`), or else the name you give it. A title BattINFO generates (`C01 cycling`) never enters, so renaming a test with data or a start time keeps its IRI, and a second run of one kind on one cell, with its own data, start time or name, gets its own. A record keeps an IRI it already has: one pinned (`iris=`, `iri=`, an `id` in a draft), imported with `ws.import_()` or given by an earlier `ws.save()`, in this session or an earlier one in the same folder, is never minted again. (A record saved by an earlier session is recognised by its content, so pin one you edit in the same save in which a colliding record joins.) When another record's identity fields mint the same IRI, that newcomer is minted from its content instead, and two records that already had one IRI are refused. A few paths mint outside this until 0.9: the component and equipment builders (`create_component_spec`, `create_equipment` and the like) give a record without `uid=` or `id=` a random IRI, `battinfo batch init` gives a cell without a serial number a random IRI recorded in its `battinfo.yaml`, and the interop importers mint from their own seeds. The [known limitations](scope.md#identifiers) list them, with what to do on each.

## The UID

The 16-character UID uses the **Crockford Base32 alphabet**
(`0-9 a-h j k m n p-t v-z`) — no `i`, `l`, `o`, or `u`, so a UID survives
being read aloud, handwritten on a cell wrapper, or retyped from a photo. It
is displayed in four dash-separated groups (`pge5-wer6-2q82-v9k0`); the first
six characters form the `short_id` used in filenames and for matching data
files to cells (`ws.add("test", datasets="glob")`).

A uid is the SHA-256 digest of the record's identity seed, cut to 80 bits and written in that alphabet, as section 5.1 of the identifier policy says. The <a href="_static/identifier-test-vectors.json">identifier test vectors</a> give cell-spec seeds with the uids BattINFO mints from them, to check another implementation against.

## Namespaces

| Namespace | Record type(s) |
|---|---|
| `/spec/` | Every reusable *description* — cell, test, material, and component specs |
| `/cell/` | Physical cells (instances) |
| `/test/` | Test executions |
| `/dataset/` | Datasets and parameter sets (both are data from one source) |
| `/material/`, `/electrode/`, `/separator/`, ... | Material and component instances |
| `/equipment/`, `/channel/` | Physical equipment units and their channels |

The full map is code, not convention: `battinfo.entities.iri_namespace_map()`.

A namespace can hold more than one record type: `/spec/` holds every kind of description, and `/dataset/` holds dataset records and parameter sets. Tooling never infers a record's type from the segment; the type lives in the record.

More segment rules keep old links alive and new ones honest:

- **Legacy segments are permanent aliases.** Superseded namespaces
  (`/material-spec/`, `/electrode-spec/`, the older `/cell-type/` forms, ...)
  keep resolving forever — anything ever minted stays dereferenceable.
- **Parameter sets minted under `/spec/` before 2026-10-11 keep their IRIs.** Each resolves as a superseded record that points at its replacement, a new `/dataset/` record with a uid of its own. A uid is never reused under another namespace.
- **Reserved segments** (`id`, `def`, `ontology`, `vocab`, `doc`, `context`, `resolver`, `schema`, `shapes`, `profile`, `ns`, `twin`, `w3id`, `raw`, `inferred`, `turtle`, `latest`, `source`, `versions`) can never become record namespaces. The standard, the resolver and the publisher branches use them. The list, with a reason for each, is `src/battinfo/data/namespace/reserved-segments.json` (`battinfo.entities.RESERVED_NAMESPACE_SEGMENTS`).

## Definitions under def/

Publishers define their own terms under `https://w3id.org/battinfo/def/{prefix}/`, where the prefix is their number in the [prefix register](https://github.com/BIG-MAP/BattINFO/blob/main/src/battinfo/data/namespace/prefixes.json). Each vocabulary is kept in the [`def/` folder](https://github.com/BIG-MAP/BattINFO/tree/main/def) of the repository, released by pull request, and served with a page for each release at [big-map.github.io/BattINFO/def/](https://big-map.github.io/BattINFO/def/). The rules for adding a vocabulary or a release are in [def/README.md](https://github.com/BIG-MAP/BattINFO/blob/main/def/README.md), and section 6.6 of the identifier policy governs them.

## Why w3id.org (the PURL layer)

`w3id.org` is the W3C Permanent Identifier Community Group's redirect
service: a community-maintained, permanently-hosted layer of indirection.
The `https://w3id.org/battinfo/...` IRIs redirect to wherever the registry
resolver actually lives today — so records cite an address that outlives any
single server, domain, or hosting decision.

Dereferencing follows linked-data convention: a record IRI names the *thing*
(a cell, a test), not a document, so the resolver answers with a **303
redirect** to a representation chosen by content negotiation — JSON-LD (or
Turtle) for machines, a human-readable landing page for browsers.

Records also never disappear. A withdrawn record gets a **tombstone** — the
resource stays dereferenceable, marked `owl:deprecated` and pointing at its
replacement where one exists — never a 404. An IRI that once resolved always
resolves.

> **Status:** the resolver and content negotiation are live for published
> records — a request with `Accept: application/ld+json` (or `text/turtle`)
> returns the machine-readable record with no login. In a *browser*, the
> human landing page sits behind the platform's sign-in gate during the soft
> launch, so a scanned label may show a sign-in prompt while a harvester gets
> data from the same IRI. Records that were never published to the registry
> return `404 Record not found`.

## Enforcement

The policy is linted, not aspirational:

- `.tools/quality/lint_identifier_policy.py` checks every canonical record's
  IRIs, UID shapes, and `short_id`s in CI.
- Records carry `id` (the IRI), `short_id`, and `identifier`
  (`<entity-type>:<uid>`) — all derived, never hand-authored. Draft inputs
  omit them; saving canonizes them.

## Handles and titles are not identifiers

A record may also carry a `handle`, a short readable slug such as `flores-ocv/graphite-aq-1-063b77-cell` that is unique within one registry workspace, and a `name`, its title. Both are display text: they can be corrected without touching the IRI, and nothing should be derived from them. [Name your records](howto/name-your-records.md) shows how to build them and how to pin an IRI when a title changes.
