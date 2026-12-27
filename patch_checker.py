"""Check a device patch report CSV for compliance problems.

Portfolio project by Jay Doshi. Reads an export with the columns
hostname, owner, os, last_patch_date, pending_critical, pending_total,
reboot_pending, and last_seen, then reports devices that are overdue
for patching, missing critical patches, waiting on a reboot, or not
seen recently. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

REQUIRED_COLUMNS = ("hostname", "owner", "os", "last_patch_date",
                    "pending_critical", "pending_total",
                    "reboot_pending", "last_seen")
YES_VALUES = ("yes", "y", "true", "1")
NO_VALUES = ("no", "n", "false", "0", "")


@dataclass
class Device:
    hostname: str
    owner: str
    os: str
    last_patch_date: date | None
    pending_critical: int
    pending_total: int
    reboot_pending: bool | None
    last_seen: date | None


@dataclass
class Finding:
    hostname: str
    issue: str
    severity: str = "warning"  # warning or critical


def parse_date(raw: str, line: int, column: str) -> date | None:
    raw = raw.strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValueError(
            f"Line {line}: {column} must be YYYY-MM-DD, got {raw!r}")


def parse_count(raw: str, line: int, column: str) -> int:
    raw = raw.strip()
    if not raw:
        return 0
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(
            f"Line {line}: {column} must be a whole number, got {raw!r}")
    if value < 0:
        raise ValueError(f"Line {line}: {column} cannot be negative")
    return value


def parse_reboot(raw: str) -> bool | None:
    value = raw.strip().lower()
    if value in YES_VALUES:
        return True
    if value in NO_VALUES:
        return False
    return None


def load_devices(path: str | Path) -> list[Device]:
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError("CSV file is empty or has no header row")
        missing = [c for c in REQUIRED_COLUMNS if c not in reader.fieldnames]
        if missing:
            raise ValueError(f"Missing required column(s): {', '.join(missing)}")
        devices: list[Device] = []
        for line, row in enumerate(reader, start=2):
            values = {c: (row.get(c) or "").strip() for c in REQUIRED_COLUMNS}
            if not any(values.values()):
                continue
            if not values["hostname"]:
                raise ValueError(f"Line {line}: hostname is required")
            devices.append(Device(
                hostname=values["hostname"],
                owner=values["owner"],
                os=values["os"],
                last_patch_date=parse_date(
                    values["last_patch_date"], line, "last_patch_date"),
                pending_critical=parse_count(
                    values["pending_critical"], line, "pending_critical"),
                pending_total=parse_count(
                    values["pending_total"], line, "pending_total"),
                reboot_pending=parse_reboot(values["reboot_pending"]),
                last_seen=parse_date(values["last_seen"], line, "last_seen"),
            ))
    if not devices:
        raise ValueError("No devices found in CSV")
    return devices


def check(devices: list[Device], as_of: date | None = None,
          max_patch_days: int = 30, stale_days: int = 14,
          pending_warn: int = 10) -> list[Finding]:
    """Return one finding per problem, in report order.

    A device patched more than twice the allowed window ago, or with
    any critical patch pending, is critical. The rest are warnings
    that still need a follow up ticket.
    """
    as_of = as_of or date.today()
    host_counts = Counter(d.hostname.lower() for d in devices)
    findings: list[Finding] = []
    for device in devices:
        host = device.hostname
        if host_counts[host.lower()] > 1:
            findings.append(Finding(host, "duplicate hostname", "critical"))
        if not device.owner:
            findings.append(Finding(host, "no owner assigned"))
        if not device.os:
            findings.append(Finding(host, "missing operating system"))
        if device.last_patch_date is None:
            findings.append(Finding(
                host, "no patch date recorded", "critical"))
        elif device.last_patch_date > as_of:
            findings.append(Finding(
                host, "patch date is in the future "
                      f"({device.last_patch_date.isoformat()})"))
        else:
            age = (as_of - device.last_patch_date).days
            if age > max_patch_days:
                severity = "critical" if age > 2 * max_patch_days else "warning"
                findings.append(Finding(
                    host, f"last patched {age} days ago "
                          f"({device.last_patch_date.isoformat()}), "
                          f"limit is {max_patch_days} days", severity))
        if device.pending_critical > 0:
            findings.append(Finding(
                host, f"{device.pending_critical} critical patch(es) pending",
                "critical"))
        if device.pending_total < device.pending_critical:
            findings.append(Finding(
                host, "pending total is less than pending critical, "
                      "check the export"))
        elif device.pending_total > pending_warn:
            findings.append(Finding(
                host, f"{device.pending_total} patches pending in total"))
        if device.reboot_pending is None:
            findings.append(Finding(host, "unknown reboot_pending value"))
        elif device.reboot_pending:
            findings.append(Finding(
                host, "reboot pending, patches will not finish until restart"))
        if device.last_seen is None:
            findings.append(Finding(host, "never seen by the patch tool"))
        elif (as_of - device.last_seen).days > stale_days:
            days = (as_of - device.last_seen).days
            findings.append(Finding(
                host, f"not seen in {days} days "
                      f"(last seen {device.last_seen.isoformat()})"))
    return findings


def summary(devices: list[Device], findings: list[Finding]) -> dict:
    flagged = {f.hostname for f in findings}
    return {
        "devices": len(devices),
        "compliant": len(devices) - len(flagged),
        "findings": len(findings),
        "critical": sum(1 for f in findings if f.severity == "critical"),
    }


def format_report(devices: list[Device], findings: list[Finding],
                  as_of: date) -> str:
    stats = summary(devices, findings)
    lines = [
        "Patch compliance check",
        "======================",
        f"As of    : {as_of.isoformat()}",
        f"Devices  : {stats['devices']}",
        f"Compliant: {stats['compliant']}",
        f"Findings : {stats['findings']} ({stats['critical']} critical)",
        "",
    ]
    if not findings:
        lines.append("All devices are patched and compliant.")
    else:
        for finding in findings:
            marker = "CRITICAL" if finding.severity == "critical" else "warning"
            lines.append(f"  [{marker}] {finding.hostname}: {finding.issue}")
    return "\n".join(lines) + "\n"


def to_json(devices: list[Device], findings: list[Finding],
            as_of: date) -> str:
    payload = {
        "as_of": as_of.isoformat(),
        "summary": summary(devices, findings),
        "findings": [
            {"hostname": f.hostname, "issue": f.issue,
             "severity": f.severity}
            for f in findings
        ],
    }
    return json.dumps(payload, indent=2) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check a device patch report CSV for compliance")
    parser.add_argument("file", help="Patch report CSV (columns: "
                        + ", ".join(REQUIRED_COLUMNS) + ")")
    parser.add_argument("--as-of", help="Check date, YYYY-MM-DD "
                        "(default: today). Useful for repeatable reports.")
    parser.add_argument("--max-patch-days", type=int, default=30,
                        help="Warn when the last patch is older than this "
                             "many days (default: 30)")
    parser.add_argument("--stale-days", type=int, default=14,
                        help="Warn when a device was last seen more than "
                             "this many days ago (default: 14)")
    parser.add_argument("--json", action="store_true",
                        help="Print JSON instead of the text report")
    args = parser.parse_args(argv)

    if args.max_patch_days < 0 or args.stale_days < 0:
        print("Error: day thresholds cannot be negative", file=sys.stderr)
        return 2
    try:
        as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()
    except ValueError:
        print(f"Error: --as-of must be YYYY-MM-DD, got {args.as_of!r}",
              file=sys.stderr)
        return 2
    try:
        devices = load_devices(args.file)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    findings = check(devices, as_of=as_of,
                     max_patch_days=args.max_patch_days,
                     stale_days=args.stale_days)
    if args.json:
        print(to_json(devices, findings, as_of), end="")
    else:
        print(format_report(devices, findings, as_of), end="")
    # Exit 1 when anything needs attention, 2 for bad input above.
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
