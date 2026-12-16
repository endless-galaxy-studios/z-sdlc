# Factory

This project runs the z-sdlc software factory: issue-driven agent stages on self-hosted runners, as
the `factory` bundle installs them. The rules are `[sdlc-root]/process/factory.md` (D1 stage contract,
D2 credential boundary, D3 planning tier, D4 production tier, D5 improve loop, D6 browser host, D7 open
work); what to set up before the first run is its Enablement section.

**The factory workflows are rendered.** Each `.github/workflows/factory-*.yml` is `.github/factory/templates/<same
name>` with this project's settings (`factory.json`, and `planning.json`'s database) put in by
`render.py`. Edit the settings and run `python3 .github/factory/render.py`; CI's
`render.py --check` refuses a workflow edited by hand. Templates, scripts, guards and the stack
profile come from z-sdlc and are refreshed by `sdlc-migrate`; change them there.

## Operating notes

This file is the project's: record its runners, hosts, environments and anything else an operator
needs here. `sdlc-migrate` never overwrites it.

## Enablement record

What's particular to this project's install (`[sdlc-root]/process/factory-runbook.md` § 0 and § 1), kept by
`sdlc-run-runbook factory-enablement` (`[sdlc-root]/process/runbooks.md` § The record): where it departs from the
organization's answers, decisions still open, and what only CD can do, each with whether it's done. The
organization's answers stay in the organization's record.

**Status:** not started

**Next:** § 2, the inventory.

| # | Question | Answer | Done, open or deferred |
|---|---|---|---|

**Inventory** (runbook § 2): the stack-fit table, the hosts that deploy from git, the production
host's profile, credential reach, and the "New" items.

**State** (runbook § 3): each step's check, with its date and result.

**Deferred:** what was left for later, and who owns it.
