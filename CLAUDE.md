# Storage Check

## Agent skills

### Issue tracker

GitHub Issues of `chanyut-lisawat/mac-storage-check`. The repo is public: never put the user's machine-specific data in issues. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `CONTEXT.md` and `docs/adr/` at the repo root (created when needed). See `docs/agents/domain.md`.

## How we work

- Per issue: tests first (confirm red), implement, one review by a fresh sub-agent, fix its findings, commit with `Closes #N`.
- Testing: while working, run only the tests for what changed. Run the full suite once before committing, on all three interpreters: `python3`, `/usr/bin/python3` (3.9, the floor) and `/opt/homebrew/bin/python3`.
- Review findings are input, not orders: fix what is right, and say why for any finding left as is.
- After committing, ask before pushing: the repo is public.
- Report in Thai, short: what changed, test results, and what needs the user's decision (about 10 lines). Details on request.
- Do what was asked. Other work worth doing goes in a list at the end of the report, untouched.
