# Patch Compliance Checker

A small Python CLI that reads a device patch report CSV and lists the
machines that need attention: overdue for patching, critical patches
still pending, waiting on a reboot, not seen by the patch tool in
weeks, or missing an owner to chase.

*Portfolio project by Jay Doshi, built to demonstrate IT support and
endpoint management basics. The sample devices are made up, not from a
real workplace.*

## Why I built it

Patch dashboards show percentages, but the actual work is a list of
specific machines and the people who own them. This tool turns one
export into that fix list in a single pass, with the worst cases
marked critical, so follow up tickets can be created straight from
the report.

## What it checks

- Critical patches pending, or no patch date recorded (critical)
- Last patched more than 30 days ago by default, critical past
  double the limit
- Duplicate hostnames, compared without case (critical)
- Reboot pending, since patches do not finish until the restart
- Devices not seen in 14 days by default, which often means the
  laptop is offline, shelved, or the agent is broken
- Missing owner or operating system, unknown reboot values, patch
  dates in the future, and exports where the pending total is less
  than the pending critical count

## Tech

Python 3.10+ standard library only. No external dependencies.

## Usage

Input CSV columns: `hostname, owner, os, last_patch_date,
pending_critical, pending_total, reboot_pending, last_seen`, with
dates in `YYYY-MM-DD` format. Sample data is in
`data/sample_devices.csv`.

```bash
git clone https://github.com/jaydoshi2510/patch-compliance-checker.git
cd patch-compliance-checker
python3 patch_checker.py data/sample_devices.csv --as-of 2026-12-27
```

Real output from the sample file:

```text
Patch compliance check
======================
As of    : 2026-12-27
Devices  : 8
Compliant: 4
Findings : 10 (4 critical)

  [warning] LT-1002: last patched 47 days ago (2026-11-10), limit is 30 days
  [CRITICAL] LT-1002: 2 critical patch(es) pending
  [warning] LT-1003: no owner assigned
  [CRITICAL] LT-1003: last patched 103 days ago (2026-09-15), limit is 30 days
  [CRITICAL] LT-1003: 1 critical patch(es) pending
  [warning] LT-1003: 14 patches pending in total
  [warning] LT-1003: reboot pending, patches will not finish until restart
  [warning] LT-1003: not seen in 26 days (last seen 2026-12-01)
  [warning] DK-2001: reboot pending, patches will not finish until restart
  [CRITICAL] LT-1005: no patch date recorded
```

The `--as-of` flag pins the check date so a report can be repeated later
and give the same answer. Without it, the tool uses today.

More options:

```bash
python3 patch_checker.py data/sample_devices.csv --json
python3 patch_checker.py data/sample_devices.csv --max-patch-days 45 --stale-days 7
```

Exit codes: 0 when every device is compliant, 1 when findings exist,
2 for a missing or invalid file. That makes it easy to run on a
schedule.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

19 tests cover CSV loading and validation, overdue and critical
patch rules, duplicate hostnames, reboot and stale device checks,
summary counts, JSON output, and CLI exit codes.

## Project structure

```text
patch_checker.py            # loader, compliance rules, report, CLI
data/sample_devices.csv     # made up sample patch report
tests/test_patch_checker.py # unit and CLI tests
```

## What this demonstrates

Endpoint patch management basics applied to a support problem: why
reboot pending and unseen devices quietly break compliance numbers,
defensive parsing of messy exports with clear line level errors, and
a small CLI with script friendly exit codes. Built as a portfolio
project with simulated data.

## Future improvements

- CSV export of findings for ticket imports
- Group summary by owner, to send one reminder per person
- Operating system end of life check

## License

MIT, see [LICENSE](LICENSE).
