---
name: compare
description: >-
  Finds breaking changes between two versions of an OpenAPI (3.0, 3.1) or Swagger 2.0 API
  description: removed endpoints, new required parameters or properties, changed types,
  narrowed enums and limits, removed response fields, tightened security. Gives a verdict
  (BREAKING, RISKY, COMPATIBLE), the semantic-version bump, and a fix for each finding. Use when
  the user shares two versions of an API spec, asks whether an API change is backwards
  compatible or breaking, what version bump a spec change needs, or asks to review changes to an
  openapi.yaml, swagger.json or similar file before merging or releasing. Not for writing a spec
  from scratch, validating a single spec's syntax, or GraphQL and gRPC.
argument-hint: "[old-spec new-spec | spec-file [base-ref]]"
allowed-tools: Read Glob Grep
---

# Compare two versions of an API description

Produce a verdict-first compatibility review. The review is read-only: never edit the spec or
the code unless the user asks for a fix.

## 1. Get the two versions

| Situation | What to do |
|---|---|
| Two files are named or attached | The first is the old version, the second the new one. If the order is unclear, ask. |
| One spec file, and the old version is in git | The working copy is the new version. The old one needs a git command (`git show <base>:<path>`, with `<base>` the tag or branch the user names, else the merge base with the default branch, else `HEAD`). This skill's own tools only read files, so ask the user before running it: it needs a shell in the user's repository, as in Claude Code. Where there is none, or the user declines, ask them to attach the old version or save it to a separate file. |
| No file named | Look for `**/openapi*.{yaml,yml,json}`, `**/swagger*.{yaml,yml,json}` and `**/openapi/*.yaml` with Glob; ask if there are several. |
| External `$ref`s to other files | Read those files too, or ask for the bundled single-file version. Say which references were not compared. |
| The two versions are different formats (Swagger 2.0 and OpenAPI 3.x) | Compare them after mapping 2.0 onto 3.x, as the last section of the rules describes. |

## 2. Compare them systematically

Read [references/rules.md](references/rules.md) first. The direction matters: requests are what
clients send, responses are what clients receive.

Work through the comparison in this order, so nothing is skipped:

1. **Inventory.** List every operation in both versions as `METHOD /path`, treating path
   parameters by position (`/users/{id}` and `/users/{userId}` are the same operation).
2. **Operations** removed, added, renamed `operationId`s, new `deprecated` flags.
3. **Security schemes** defined in both (`components.securitySchemes`, or `securityDefinitions`).
4. **For each operation in both:** security, then parameters, then the request body, then each
   response status with its media types, headers and schema.
5. **Schemas:** resolve `$ref`s inside the file (`#/components/schemas/...`, `#/definitions/...`),
   merge `allOf` parts, and compare property by property, recursing into nested objects, array
   `items` and `additionalProperties`. Stop at a schema already being compared (recursive types).
   A change in a shared schema affects every operation that uses it: list them.
6. **Servers** (`servers`, or `schemes` + `host` + `basePath` in Swagger 2.0).
7. **Webhooks and callbacks**, if either version has them, with the directions swapped.

**Large files.** Read shows a limited number of lines at a time, so do not try to hold either
file whole. Use Grep with line numbers to map each file first (path keys such as `^  /` in YAML,
`operationId`, `components:`, `schemas:`, `definitions:`, and the names of the schemas you need),
then Read each section with an offset and limit, the old and new version of the same section
together. Keep a running list of findings per operation as you go. A JSON file minified onto a
few lines cannot be read in sections: ask for a formatted copy.

## 3. Write the review

Start with one line: the verdict, the version bump, and the number of breaking changes.

- **BREAKING** when any change can make a client written against the old version fail.
- **RISKY** when some clients may fail (new enum values in responses, a changed operationId, a
  new success status).
- **COMPATIBLE** otherwise.

The bump is major for breaking changes, minor for additions or risky changes, patch for
documentation-only changes.

Then:

1. **Breaking changes**, most serious first. For each: the operation and field, what a client
   will experience (rejected request, missing field, parse error, 401/403), and the fix.
2. **Risky changes.**
3. **Other changes**: one short list of additions.
4. **Before releasing**: versioning, a deprecation period, or a new endpoint, as the findings
   call for.

Say which parts were not compared (external references not read, sections skipped). This is a
reading of the two descriptions, not of the server's behaviour.
