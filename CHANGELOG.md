# Changelog

## 0.1.1 — 2026-12-19

Rule catalogue (both editions; the full edition now ships the same `references/rules.md`):

- New rules: parameter `style`/`explode` and Swagger 2.0 `collectionFormat` changes, changed
  defaults, response headers that are no longer required and their schemas, discriminator
  changes, redefined security schemes and OAuth flows, `readOnly`/`writeOnly` flips, a `type`
  added to an untyped request schema, widened limits and changed formats in responses, `const`,
  Swagger 2.0 `x-nullable`, webhooks and callbacks (directions swapped).
- Exclusive bounds compare by their effective value, so a 3.0 `exclusiveMinimum: true` and its
  3.1 number form are the same bound; `multipleOf` changed to a divisor of the old value is no
  longer breaking.
- Security: alternatives (OR) and schemes within one (AND) spelled out.

Directory edition (`plugin/`):

- The skill asks before running `git show`, which its read-only tools do not cover, and falls
  back to asking for the old file; guidance for reading large specs in sections with Grep and
  Read.
- README and description no longer overstate the catalogue or say that nothing leaves the
  machine; the catalogue is linked from the README.

Analyzer (full edition):

- Fixed: renaming a path parameter (`/users/{id}` to `/users/{userId}`) was reported as a removed
  and a new required parameter; path parameters now match by position.
- Fixed: a 3.0 exclusive bound rewritten in 3.1 form was reported as tightened.
- Fixed: a change in a schema shared by several operations was reported under the first one
  only.
- Fixed: a property that became `writeOnly` in a response, or lost `readOnly` while required in a
  request, was not reported.
- Fixed: a Swagger 2.0 `host` + `basePath` compared with the equivalent 3.x `servers` URL was
  reported as a removed server.
- Implements the new catalogue rules above.

## 0.1.0 — 2026-12-19

First release.

- `compare` skill: verdict-first compatibility review of two OpenAPI 3.0/3.1 or Swagger 2.0
  files, with the semantic-version bump and a fix for each finding.
- `compare_specs.py`: rule engine for operations, parameters, request bodies, responses,
  security and servers; follows internal `$ref`s with cycle protection, merges `allOf`, honours
  `readOnly`/`writeOnly`. Standard library only.
- `miniyaml.py`: YAML reader for spec files when PyYAML is not installed.
