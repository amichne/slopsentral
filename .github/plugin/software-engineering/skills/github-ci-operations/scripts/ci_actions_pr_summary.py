from __future__ import annotations

from ci_actions_scalars import is_array, is_object, normalized, parse_json, required_text
from ci_actions_types import ObserverError, Outcome, Snapshot, Target, TargetKind


def parse_pr_checks(raw: str, pr: str, *, required: bool = False) -> Snapshot:
    values = parse_json(raw, "gh pr checks")
    if not is_array(values):
        msg = "gh pr checks JSON must be an array"
        raise ObserverError(msg)
    checks = [parse_check(value) for value in values]
    counts = count_checks(checks)
    failed = counts.get("failed", 0)
    pending = counts.get("pending", 0)
    if not checks:
        outcome = Outcome.PENDING
        status = "awaiting_checks"
        conclusion = ""
    elif failed:
        outcome = Outcome.FAILURE
        status = "completed"
        conclusion = "failure"
    elif pending:
        outcome = Outcome.PENDING
        status = "pending"
        conclusion = ""
    else:
        outcome = Outcome.SUCCESS
        status = "completed"
        conclusion = "success"
    scope = "required checks" if required else "checks"
    summary_value = ", ".join(
        f"{counts[key]} {key}" for key in ("passed", "failed", "pending", "skipped", "total")
    )
    return Snapshot(
        target=Target(TargetKind.PR, pr, required),
        outcome=outcome,
        status=status,
        conclusion=conclusion,
        summary=f"PR {pr} {scope}: {summary_value}",
        details={"counts": counts, "checks": checks},
    )


def parse_check(value: object) -> dict[str, str]:
    if not is_object(value):
        msg = "gh pr checks entries must be objects"
        raise ObserverError(msg)
    bucket = required_text(value, "bucket", "gh pr checks").lower()
    if bucket not in {"pass", "fail", "pending", "skipping", "cancel"}:
        msg = f"gh pr checks returned unsupported bucket: {bucket}"
        raise ObserverError(msg)
    return {
        "name": required_text(value, "name", "gh pr checks"),
        "conclusion": required_text(value, "state", "gh pr checks").lower(),
        "bucket": bucket,
    }


def count_checks(checks: list[dict[str, str]]) -> dict[str, int]:
    counts = {"passed": 0, "failed": 0, "pending": 0, "skipped": 0, "total": len(checks)}
    keys = {
        "pass": "passed",
        "fail": "failed",
        "cancel": "failed",
        "pending": "pending",
        "skipping": "skipped",
    }
    for check in checks:
        counts[keys[normalized(check["bucket"])]] += 1
    return counts
