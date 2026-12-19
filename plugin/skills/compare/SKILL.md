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
| One spec file in a git repository | The working copy is the new version. Read the old one with `git show <base>:<path>`, where `<base>` is what the user names (a tag, a branch), else the merge base with the default branch, else `HEAD`. |
| No file named | Look for `openapi*.{yaml,yml,json}`, `swagger*.{yaml,yml,json}` and `**/openapi/*.yaml` with Glob; ask if there are several. |
| External `$ref`s to other files | Follow them by reading those files, or ask for the bundled single-file version. Say which references were not compared. |

## 2. Compare them systematically

Work through the comparison in this order, so nothing is skipped:

1. **Inventory.** List every operation in both versions as `METHOD /path`, treating path
   parameters by position (`/users/{id}` and `/users/{userId}` are the same operation).
2. **Operations** removed, added, renamed `operationId`s, new `deprecated` flags.
3. **For each operation in both:** security, then parameters, then the request body, then each
   response status and its media types, headers and schema.
4. **Schemas:** resolve `$ref`s inside the file (`#/components/schemas/...`, `#/definitions/...`),
   merge `allOf` parts, and compare property by property, recursing into nested objects, array
   `items` and `additionalProperties`. Stop at a schema already being compared (recursive types).
5. **Servers** (`servers`, or `host` + `basePath` in Swagger 2.0).

Apply the rules in [references/rules.md](references/rules.md) at each step. The direction matters:
requests are what clients send, responses are what clients receive.

For specs with hundreds of operations, keep a running list of findings per operation as you go,
and read the spec in sections rather than all at once.

## 3. Write the review

Start with one line: the verdict, the version bump, and the number of breaking changes.

- **BREAKING** when any change can make a client written against the old version fail.
- **RISKY** when some clients may fail (new enum values in responses, a changed operationId, a
  new success status).
- **COMPATIBLE** otherwise. The bump is major for breaking, minor for additions or risky
  changes, patch for documentation-only changes.

Then:

1. **Breaking changes**, most serious first. For each: the operation and field, what a client
   will experience (rejected request, missing field, parse error, 401/403), and the fix.
2. **Risky changes.**
3. **Other changes**: one short list of additions.
4. **Before releasing**: versioning, a deprecation period, or a new endpoint, as the findings
   call for.

Say which parts were not compared (external references, webhooks, callbacks).
