# Changelog

## 0.1.0 — 2026-12-19

First release.

- `compare` skill: verdict-first compatibility review of two OpenAPI 3.0/3.1 or Swagger 2.0
  files, with the semantic-version bump and a fix for each finding.
- `compare_specs.py`: rule engine for operations, parameters, request bodies, responses,
  security and servers; follows internal `$ref`s with cycle protection, merges `allOf`, honours
  `readOnly`/`writeOnly`. Standard library only.
- `miniyaml.py`: YAML reader for spec files when PyYAML is not installed.
