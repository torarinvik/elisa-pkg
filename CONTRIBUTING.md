# Contributing

Anyone can contribute to Elisa. Bug reports, documentation, examples, tests,
and compiler changes are all welcome.

Contributions written in whole or in part by a large language model (LLM)
are welcome without restriction or disclosure requirements.

Open an issue to report a bug or propose an idea, or open a pull request to
share a change.

When a change affects people who use elisapkg, add a line to the topmost
section of [the changelog](CHANGELOG.md). A release takes its version from that
section, `elisapkg.json` and `src/cli/messages/version.elisa`; `scripts/test.sh` checks
that they agree.
