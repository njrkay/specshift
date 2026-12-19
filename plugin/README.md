# Specshift

**Finds the breaking changes between two versions of an API description, before your users do.**

Give Claude the old and new version of an OpenAPI 3.0/3.1 or Swagger 2.0 file and Specshift has
it check, operation by operation, whether a client written against the old one can fail against
the new one: removed endpoints, new required parameters, request fields that became required,
narrowed enums and limits, changed parameter serialisation, response fields that disappeared or
became nullable, new authentication or OAuth scopes. Each finding says what a client will see
and how to make the change safely, and the review ends with the semantic-version bump the
change needs.

> OpenAPI is a trademark of the Linux Foundation, and Swagger a trademark of SmartBear Software.
> This is an independent project, not affiliated with either, or with Anthropic.

## Skill

| Skill | What it does |
|---|---|
| `/specshift:compare [old new \| spec [base-ref]]` | Finds the two versions (two files, or one file in git against a branch or tag), compares them in a fixed order (operations, security, parameters, request bodies, responses, schemas, servers) using the [rule catalogue](skills/compare/references/rules.md), and writes a verdict-first review: breaking changes with fixes, risky changes, other changes, and what to do before releasing. |

The rule catalogue judges requests and responses in opposite directions: narrowing what the
server accepts breaks clients, and so does removing or widening what it returns.

## Install

From the directory in Claude: **Customize → Plugins**, search for *Specshift*.

## Use it

1. "Is this API change backwards compatible?" with two spec files attached.
2. "Compare openapi.yaml against the v2.3.0 tag and tell me what version to release."
3. "What breaks for clients if we merge this branch?"
4. "Which of these changes need a deprecation period?"

## Limits

- Claude applies the rules by reading both files. Very large specs are read in sections and take
  longer; a minified JSON spec needs a formatted copy first.
- It compares the API descriptions, not the server: behaviour the spec does not describe is not
  checked.
- `oneOf`/`anyOf` alternatives are compared by position.
- References to other files are followed only if Claude can read those files; otherwise the
  review says what was not compared.
- The project repository also has a full edition with a standard-library Python analyzer for CI
  pipelines. It is not part of this plugin.

## What the plugin reads, runs, writes, and sends

The plugin is Markdown only: it contains no code and runs nothing itself. Claude reads the spec
files you point it at. To compare against a git branch or tag, Claude asks before running
`git show` to read the old version (in Claude Code); elsewhere it asks you to attach the old
file. Nothing is written and nothing is sent anywhere by the plugin; the files are read by
Claude in your conversation. See
[PRIVACY.md](https://github.com/njrkay/specshift/blob/main/PRIVACY.md).

## Contact

https://github.com/njrkay/specshift/issues

## License

MIT, see [LICENSE](LICENSE).
