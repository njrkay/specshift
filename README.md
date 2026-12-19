# Specshift

**Finds the breaking changes between two versions of an API description, before your users do.**

Give Specshift the old and new version of an OpenAPI 3.0/3.1 or Swagger 2.0 file and it tells
you whether a client written against the old one can fail against the new one: removed
endpoints, new required parameters, request fields that became required, narrowed enums and
limits, response fields that disappeared or became nullable, new authentication or OAuth scopes.
Each finding says what a client will see and how to make the change safely, and the review ends
with the semantic-version bump the change needs.

> OpenAPI is a trademark of the Linux Foundation, and Swagger a trademark of SmartBear Software.
> This is an independent project, not affiliated with either, or with Anthropic.

**Try it without Claude:**

```bash
python3 skills/compare/scripts/compare_specs.py old.yaml new.yaml --include-info
```


## Two editions

This repository holds two editions of the plugin:

- **`plugin/`, the Claude directory edition.** Markdown skills only, with no hooks and no scripts,
  as the directory requires of publishers that are not Verified organizations. Claude applies
  the rule catalogue itself by reading both files, with no analyzer. Install it from
  **Customize → Plugins** in Claude. See [plugin/README.md](plugin/README.md).
- **The repository root, the full edition** described below, with the bundled analyzer. It is
  not in the directory; install it locally with `claude --plugin-dir ./specshift`.

Both editions use the same rule catalogue,
[skills/compare/references/rules.md](skills/compare/references/rules.md) (the tests check that
the copy in `plugin/` is identical).

## What it does

| Component | Where it runs | What it does |
|---|---|---|
| `/specshift:compare [old new \| spec [base-ref]]` (skill) | Claude Code, or wherever Claude can run Python | Finds the two versions (two files, or one file in git against a branch or tag), runs the analyzer, and writes a verdict-first review: breaking changes with their fixes, risky changes, other changes, and what to do before releasing. Also triggers on its own when you ask whether an API change is backwards compatible. |
| `skills/compare/scripts/compare_specs.py` | anywhere Python 3.9+ runs | The rule engine. Standard library only, no network. Usable on its own and in CI (`--exit-code`). |
| `skills/compare/scripts/miniyaml.py` | same | A small YAML reader for spec files, used when PyYAML is not installed. |

Verdicts: **BREAKING** (some client can fail), **RISKY** (some clients may fail: new enum values
in responses, a changed operationId, a new success status), **COMPATIBLE**. The suggested bump is
major for breaking changes, minor for additions or risky changes, patch otherwise.

### What it checks

- **Operations:** removed paths and operations (noting ones that were already deprecated),
  renamed path parameters (matched by position, not breaking), changed operationIds, new
  deprecations.
- **Parameters:** new required parameters, optional ones becoming required, removed parameters,
  parameters moved between query, header, path and cookie, changed `style`/`explode` (or
  Swagger 2.0 `collectionFormat`), changed defaults, and every schema rule below.
- **Request bodies and parameters (narrowing breaks):** new required properties, removed
  enum values, lower `maximum`/`maxLength`/`maxItems`, higher `minimum`/`minLength`/`minItems`,
  new or changed `pattern`, `multipleOf` that the old value is not a multiple of, tighter
  exclusive bounds (3.0 `exclusiveMinimum: true` and its 3.1 number form compare as the same
  bound), changed types (integer to number is fine, the reverse is not), null no longer
  accepted, removed media types, closed `additionalProperties`, fewer `oneOf`/`anyOf`
  alternatives, removed discriminator values, `readOnly` removed from a required property.
- **Responses (removing or widening breaks):** removed properties (or properties that became
  `writeOnly`), properties no longer required, changed types, newly nullable values, removed
  success statuses, media types and headers, headers no longer required, a changed
  discriminator property; new enum values, new subtypes, new success statuses, widened limits
  and changed formats are risky.
- **Security:** authentication added to an open operation, a scheme removed or extra OAuth
  scopes required (a new alternative is fine), a scheme redefined under the same name (type,
  apiKey name or location, http scheme), an OAuth flow removed or its URLs changed.
- **Servers:** removed server URLs (`servers`, or `host` + `basePath` in Swagger 2.0).

`$ref`s inside the file are followed (with cycle protection), and a change in a shared schema is
reported under every operation that uses it; `allOf` is merged; `readOnly` fields are ignored
in requests and `writeOnly` fields in responses. External `$ref`s to other
files are not fetched: they are listed as not compared, and the skill asks for a bundled file.

## Install

This full edition is installed from a checkout: `claude --plugin-dir ./specshift`. (The
directory's **Customize → Plugins** listing installs the Markdown-only edition in `plugin/`.)

Requirements: Python 3.9 or later where the review runs. On Windows the skill uses `python` or
`py -3` when `python3` is not present.

## Use it

1. "Is this API change backwards compatible?" with two spec files attached.
2. "Compare openapi.yaml against the v2.3.0 tag and tell me what version to release."
3. "What breaks for clients if we merge this branch?" in a repository with an OpenAPI file.
4. "Which of these changes need a deprecation period?"

**Standalone / CI**

```bash
git show origin/main:openapi.yaml > /tmp/old.yaml
python3 skills/compare/scripts/compare_specs.py /tmp/old.yaml openapi.yaml --exit-code   # 2 breaking, 1 risky, 3 unreadable
python3 skills/compare/scripts/compare_specs.py old.json new.json --format json          # machine-readable findings
```

## Limits

- It compares the API description, not the implementation: a server that already behaved
  differently from its spec is not detected.
- `oneOf`/`anyOf` alternatives are compared by position; reordering them can produce findings.
- The built-in YAML reader covers the block style that spec files use. It refuses anchors,
  aliases, tags and multi-document files (convert to JSON, or install PyYAML, which is then
  used automatically).
- Webhooks, callbacks and links are not compared yet.

## What the plugin reads, runs, writes, and sends

- **Reads:** the two spec files you point it at. In a git repository the skill reads the old
  version with `git show`, after asking.
- **Runs:** the bundled Python scripts, and `git show` / `git merge-base` when comparing against
  a branch or tag, each after Claude Code asks for permission. Nothing is installed; there are
  no dependencies and no compiled code. `.github/` and `tests/` are development files that the
  plugin never runs.
- **Writes:** only the old version of a spec, to a temporary file outside your repository, when
  it comes from git.
- **Sends:** nothing. The scripts make no network requests and do not follow external `$ref`s.

See [PRIVACY.md](PRIVACY.md).

## Test it

```bash
python3 tests/test_specshift.py      # analyzer rules, YAML reader, command line
python3 tests/check_submission.py    # the directory's pre-submission rules
claude plugin validate .
```

CI runs the tests on Linux, macOS and Windows with Python 3.9 (3.10 on Linux) and 3.13, and
checks both editions against the directory's pre-submission rules.

## Security and contact

Report a breaking change it misses, or a false alarm, at https://github.com/njrkay/specshift/issues.

## License

MIT, see [LICENSE](LICENSE).
