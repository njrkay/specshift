# Privacy

Specshift runs on your machine and collects nothing. There is no telemetry, no account and no
service behind it: the plugin's scripts make no network requests and do not fetch external
`$ref` files.

## What it reads

The two API description files you point it at. When you compare against a git branch or tag,
the skill reads the old version with `git show`.

## What it writes

Only the old version of a spec, written to a temporary file outside your repository when it
comes from git. Delete it when you are done.

## What leaves your machine

Nothing, from the plugin. In chat on claude.ai, files you attach are processed by Claude inside
your conversation under Anthropic's own privacy policy.

## Contact

Questions or concerns: https://github.com/njrkay/specshift/issues
