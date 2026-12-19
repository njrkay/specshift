# Privacy

Specshift collects nothing. There is no telemetry, no account and no service behind it. The
directory edition (`plugin/`) is Markdown instructions only and contains no code; the full
edition's scripts make no network requests and do not fetch external `$ref` files.

## What it reads

The two API description files you point it at. When you compare against a git branch or tag,
Claude asks before running `git show` to read the old version.

## What it writes

The directory edition writes nothing. The full edition writes only the old version of a spec,
to a temporary file outside your repository, when it comes from git. Delete it when you are
done.

## What leaves your machine

Nothing, from the plugin. Files that Claude reads, or that you attach in chat, are processed by
Claude inside your conversation under Anthropic's own privacy policy.

## Contact

Questions or concerns: https://github.com/njrkay/specshift/issues
