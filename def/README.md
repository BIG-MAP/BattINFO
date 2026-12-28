# Publisher vocabularies

This folder holds the vocabularies that publishers define under `https://w3id.org/battinfo/def/{prefix}`, where `{prefix}` is the publisher's number in the [prefix register](../src/battinfo/data/namespace/prefixes.json). A vocabulary is an OWL ontology written in Turtle. Each of its releases is a folder with that file and, where the publisher wants them, a JSON-LD context and JSON Schemas for documents that use the vocabulary.

## Adding a vocabulary or a release

Open a pull request that adds `def/{prefix}/{X.Y.Z}/vocab.ttl` for a prefix you maintain ([Maintainers](#maintainers)). A first release starts the vocabulary; each later release goes in a folder of its own beside the earlier ones. Before you push, check the files against the rules below:

```bash
uv run python scripts/check_def_vocabularies.py
```

CI runs the same checks on the pull request, and also fails it when it changes a release that is already merged.

A prefix whose holder has no terms to release yet gets an empty release 0.1.0, so its address answers from the start; the first terms then go in a release of their own, such as 1.0.0.

A release goes live on the next deploy of the documentation from `main`, a few minutes after the merge. Vocabulary releases are not tied to BattINFO releases.

## Rules

- The file declares one `owl:Ontology`, `https://w3id.org/battinfo/def/{prefix}`, with no trailing slash. It gives `owl:versionIRI <https://w3id.org/battinfo/def/{prefix}/{X.Y.Z}>`, `owl:versionInfo "X.Y.Z"`, a `dcterms:title` and a `dcterms:license`.
- A version is `X.Y.Z`, or a pre-release such as `1.3.0-beta.1`, which comes before `1.3.0`.
- A merged release never changes. Fix a mistake in a new release.
- A release may name an earlier release of the same vocabulary with `owl:priorVersion`, usually the one before it.
- A term is `https://w3id.org/battinfo/def/{prefix}/{term}`. Its name starts with a letter and holds only letters, digits and underscores. A term has no version, is never removed and never takes another meaning.
- When a meaning changes, add a new term and mark the old one `owl:deprecated true`, with `dcterms:isReplacedBy` naming the new term if there is one, defined in the same release. The old term stays, deprecated, in every later release.
- Every IRI that a release describes under `def/{prefix}/` is in each later release, so a backport (such as 1.2.1 after 1.3.0) adds only terms that the later releases already have.
- Each class, property, individual, concept and concept scheme has an English label (`rdfs:label` or `skos:prefLabel` with `@en`) and a definition (`skos:definition` or `rdfs:comment`). A concept scheme may use `dcterms:title` and `dcterms:description` instead.
- A vocabulary defines terms only under its own `https://w3id.org/battinfo/def/{prefix}/`.
- A release may hold a JSON-LD context, `context.jsonld`, with one `@context` object. It holds term definitions and `@version` only, scoped contexts included, and names no other context. Every IRI is absolute, starting with a scheme and `//`, or uses a prefix the context declares. The terms it uses from the vocabulary are defined in the same release.
- Once a final release has a context, each final release that sorts above it has one too. A later context may add keys and define a key that was mapped to `null`. It leaves every other definition literally as it was, also where one block stands inside another, and adds no new alias of a keyword such as `@id`. A key that was `null` does not become `@nest`, a `@reverse` property or a `@container` of `@language`, `@id` or `@type`, because those refuse a plain value. A document that uses only the keys of a context then keeps all its statements when it is read with a later one. A pre-release binds no later release, so name its context only while testing.
- That promise is about keys. It does not cover a value that a later context reads as a prefix or a term it added, what stands under a key that was `null`, or a scoped context that a document brings in through `@type`.
- A scoped context also sees the keys defined around it. In the first final release, map the blocks and keys that have no place in a block to `null` in its scoped context, but not the prefixes it uses. A later release may not add such a `null`, and without it cannot add a key to one block if another block defines the same key in another way. Two blocks that hide each other:

  ```json
  "Housing": {"@id": "ex:housing", "@context": {"Housing": null, "Tab": null, "Size": "ex:housingSize"}},
  "Tab": {"@id": "ex:tab", "@context": {"Housing": null, "Tab": null}}
  ```
- A release may hold JSON Schemas, named `{name}.schema.json`. The `$id` of each is its address, `https://w3id.org/battinfo/def/{prefix}/{X.Y.Z}/{name}.schema.json`.

## Licence

Each vocabulary states its own licence with at least one `dcterms:license` that is an IRI, such as `<https://creativecommons.org/licenses/by/4.0/>`. That licence applies to the vocabulary instead of the Apache-2.0 licence of this repository.

## Maintainers

Each prefix folder has a `README.md` that names the holder of the prefix, as in the register, and at least one maintainer, better two, who act for the holder:

```markdown
# Prefix 1234

Holder: Example Publisher

## Maintainers

- [Firstname Lastname](https://github.com/username)
```

- Anyone may open a pull request that changes a prefix, which means its folder here or its entry in the register. One of its listed maintainers opens the pull request or approves its newest commit, and a BattINFO maintainer merges it.
- The list that counts is the one on `main`, not the one in the pull request.
- A new prefix has no list on `main` yet, so a maintainer of 1000 opens or approves the pull request that adds it. That pull request adds the README too.
- When maintainers change, one of the present maintainers opens or approves the pull request, and each new one comments on it to accept.
- If no listed maintainer can be reached, BattINFO may keep the addresses of the prefix working. It does not add or change terms, and does not give the prefix to anyone else.

CI checks the README with the other rules, and the `Prefix maintainers` check compares the author and approvals of a pull request with the lists. If that check still shows a failure from before an approval, run it again.

## The release page

Each release gets a page, built from its file, so a vocabulary documents itself by what it states. The page is in the BattINFO style ([brand/](../brand/BRAND.md)), light or dark as the reader has set the docs site or their system, and stands alone, with no files from the rest of the site. Next to the title, version and licence, the page shows the ontology's `dcterms:description`, its `dcterms:publisher` (a `foaf:name` and a `foaf:homepage`), its `dcterms:creator` entries (each a `foaf:name` with a `schema:affiliation`; a person or organization named by an IRI, such as an ORCID iD or a ROR ID, is linked) and its `dcterms:issued` date, and links to the publisher's own documentation of the vocabulary when the ontology names it with `rdfs:seeAlso` or `foaf:page`. Each concept scheme is outlined with its top concepts and their narrower concepts. Each term shows its label and definition, and also its `skos:scopeNote`, its English `skos:altLabel` values, its broader and narrower terms and its SKOS matches, with a matched EMMO term shown by its name.

## Where it is served

The pages and files are published on GitHub Pages under `https://big-map.github.io/BattINFO/def/`, and w3id redirects to them:

| IRI | Serves |
|---|---|
| `https://w3id.org/battinfo/def/{prefix}` | the newest release: its `vocab.ttl`, or a page for a browser |
| `https://w3id.org/battinfo/def/{prefix}/{X.Y.Z}` | that release |
| `https://w3id.org/battinfo/def/{prefix}/{X.Y.Z}/{file}` | the file of that release, such as `context.jsonld` |
| `https://w3id.org/battinfo/def/{prefix}/{term}` | the newest release, open at the term for a browser |

The newest release is the highest final version. A pre-release is served there only while the vocabulary has no final release; after that, a term added in a pre-release resolves once a final release includes it.
