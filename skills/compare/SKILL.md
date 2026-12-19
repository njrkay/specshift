---
name: compare
description: >-
  Finds breaking changes between two versions of an OpenAPI (3.0, 3.1) or Swagger 2.0 API
  description with a bundled deterministic analyzer: removed endpoints, new required parameters
  or properties, changed types, narrowed enums and limits, removed response fields, tightened
  security. Gives a verdict (BREAKING, RISKY, COMPATIBLE), the semantic-version bump, and a fix
  for each finding. Use when the user shares two versions of an API spec, asks whether an API
  change is backwards compatible or breaking, what version bump a spec change needs, or asks to
  review changes to an openapi.yaml, swagger.json or similar file before merging or releasing.
  Not for writing a spec from scratch, validating a single spec's syntax, or GraphQL and gRPC.
argument-hint: "[old-spec new-spec | spec-file [base-ref]]"
allowed-tools: Read Glob Grep
---

# Compare two versions of an API description

Produce a verdict-first compatibility review. The review is read-only: never edit the spec or
the code unless the user asks for a fix to be made.

## 1. Get the two versions

| Situation | What to do |
|---|---|
| Two files are named or attached | Use them: the first is the old version, the second the new one. If the order is unclear, ask. |
| One spec file in a git repository | The working copy is the new version. Write the old version to a temporary file outside the repository: `git show <base>:<path> > <tmp>/old-<name>` where `<base>` is what the user names (a tag, a branch, `HEAD`), else the merge base with the default branch (`git merge-base HEAD origin/main`), else `HEAD`. Use the same file extension as the spec. |
| No file named | Look for `openapi*.{yaml,yml,json}`, `swagger*.{yaml,yml,json}`, `api*.yaml` and `**/openapi/*.yaml` with Glob. If there are several, ask which one. |
| The spec is split across files with external `$ref`s | Ask for the bundled single-file version (most tools have a `bundle` command). The analyzer reports external refs it did not follow. |
| Pasted spec text | Save each version to a temporary file first. |

## 2. Run the analyzer

Running the analyzer and `git` needs a shell, which this skill's own tools (Read, Glob, Grep) do
not include: Claude Code asks the user for permission the first time.

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/compare_specs.py <old> <new> --include-info
```

- On Windows, if `python3` is not found, use `python` or `py -3`. Python 3.9 or later is needed.
- In chat on claude.ai `${CLAUDE_SKILL_DIR}` is not substituted; run the script by its path
  relative to this file (`scripts/compare_specs.py`).
- `--format json` gives machine-readable findings; `--exit-code` exits 2 on BREAKING and 1 on
  RISKY, for use in CI.
- If it reports that YAML uses anchors, aliases or tags, ask for the file as JSON, or check
  whether PyYAML is installed (the script uses it automatically when present).
- If Python is not available at all, or the user declines, compare the two files by hand using
  [references/rules.md](references/rules.md), and say the review was manual.

## 3. Write the review

Start with one line: the verdict, the version bump, and the number of breaking changes. Then:

1. **Breaking changes**, most serious first. For each: the operation and field, what a client
   written against the old version will experience (rejected request, missing field, parse
   error, 401/403), and the fix from the analyzer in plain words.
2. **Risky changes**: things that break some clients (new enum values in responses, a renamed
   operationId that changes generated SDK method names, a new success status).
3. **Other changes**: one short list of additions, unless the user asked for detail.
4. **Before releasing**: whether to version the API, announce a deprecation period, or ship
   the change behind a new endpoint. Keep it to what the findings call for.

Quote rule IDs only when the user is going to look them up or wire the script into CI.

## 4. What the rules mean

The full catalogue, with severities, is in [references/rules.md](references/rules.md); the
analyzer implements it except for webhooks and callbacks. In short: a change is breaking when a
client built against the old version can fail against the new one.
Requests and responses are judged in opposite directions:

- **Requests (the client sends):** narrowing breaks: a new required parameter or property, an
  optional one becoming required, a removed enum value, a lower maximum or higher minimum, a
  new pattern, a type that no longer accepts the old values, a removed media type, closing
  `additionalProperties`, a changed `style`/`explode`, new authentication or extra OAuth scopes,
  a redefined security scheme.
- **Responses (the server sends):** removing or widening breaks: a removed property, a property
  no longer in `required`, a changed type, a value that can now be null, a removed success
  status or media type, a removed or no-longer-required response header, a property that became
  `writeOnly`. New enum values, new subtypes, and widened limits or changed formats are risky.
- **Not breaking:** new operations, optional parameters, optional request properties, new
  response properties, new error statuses, widened request limits, deprecation markers, a
  renamed path parameter, a 3.0 exclusive bound rewritten in 3.1 form.

`readOnly` properties are ignored on the request side and `writeOnly` ones on the response side.
`allOf` parts are merged; `oneOf`/`anyOf` alternatives are compared by position.
