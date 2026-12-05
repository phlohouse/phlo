# Architecture Decision Records

Architecture Decision Records (ADRs) freeze the contracts Phlo depends on:
identity, authority, state, and compatibility rules that code and plans must
follow once a decision is accepted.

Each record lives in this folder as `NNNN-short-title.md`. To add one, take the
next free number and write the record with a `## Status` section; nothing else
needs editing. The table below is generated from the records when the docs
site is built (`python3 scripts/check_adr_index.py --write`), so parallel pull
requests that each add an ADR do not conflict.

<!-- adr-table -->
