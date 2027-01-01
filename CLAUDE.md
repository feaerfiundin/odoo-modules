# Instructions for Claude Code

- Every change to a module of this repo follows the routine of the `odoo:odoo-workflow` skill
  (plugin `odoo` from https://github.com/feaerfiundin/claude_skills): comments and tests written
  with the code, OCA linters, check on a neutralized test database, refactoring (3 rounds),
  code review (3 rounds) and security audit (2 rounds), documentation, commit. Small changes
  use the reduced form described in the skill.
- Conventions: `odoo:odoo-conventions`, based on the Odoo Coding and Git guidelines and on the
  OCA Guidelines. Comments: Summary / Parameters / Return, in English.
- Linters: `ruff` with the OCA `.ruff.toml` and `pylint_odoo` with the OCA mandatory checks
  (`--manifest-required-authors` set to the authors used here); new or changed code must pass.
- Minimal diff: do not reformat or restructure existing files only to apply the conventions;
  a restructuring starts with a `[MOV]` commit that only moves code.
- Files within 500-550 lines, one feature per file, shared code in helpers; a model is
  extended only once per module (long models are split into mixins).
- Commit messages: `[TAG] module: imperative summary` in English, the why in the body.
- This repo is public: no company data (company or people names, hosts, addresses,
  credentials); tests use made-up data only.
- Changes to permissions or to visible behaviour are confirmed by the user first.
- Push only after the user confirms.
- A new module is added to the table in the repo `README.md`.
