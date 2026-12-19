# Changelog

## 1.0.0 — 2026-12-19

First release, in two editions.

Rule catalogue (`references/rules.md`, shared by both editions):

- Requests and responses judged in opposite directions: narrowing what the server accepts and
  removing or widening what it returns are breaking.
- Operations, security (alternatives and scopes, redefined schemes, OAuth flows), parameters
  (location, required, `style`/`explode`, Swagger 2.0 `collectionFormat`), request bodies,
  responses (statuses, media types, headers), schemas (types, nullability, enums and `const`,
  limits with 3.0 and 3.1 exclusive bounds, patterns, formats, defaults, `additionalProperties`,
  `readOnly`/`writeOnly`, `allOf`/`oneOf`/`anyOf`, discriminators), servers, webhooks and
  callbacks, and the Swagger 2.0 mapping.

Directory edition (`plugin/`, Markdown skill only):

- `compare` skill: verdict-first compatibility review (BREAKING, RISKY, COMPATIBLE) with the
  semantic-version bump and a fix for each finding. Reads large specs in sections, and asks
  before using `git show` for an old version.

Full edition (repository root, local install):

- `compare_specs.py`: standard-library analyzer that implements the catalogue, follows internal
  `$ref`s with cycle protection, matches path parameters by position, and reports a change in a
  shared schema under every operation that uses it. `--format json` and `--exit-code` for CI.
- `miniyaml.py`: YAML reader for spec files when PyYAML is not installed.
- 140 tests, run in CI on Linux, macOS and Windows.
