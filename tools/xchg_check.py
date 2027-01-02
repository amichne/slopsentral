"""Hold the tree of every host, and what xchg reports about it, to exact findings.

xchg must ingest each published tree and project it back unchanged. `CHECK_FINDINGS` states the
exact findings of `xchg check` for each tree.

A value that a host cannot hold is dropped or changed with a finding, and the tree stays valid.
So five tables state every finding that the projection to each host reports. `kind_of` gives each
finding one kind, and `gate` names the table of that kind: `HOOK_FINDINGS`, `PRELOAD_FINDINGS`,
`AGENT_FINDINGS`, `ELSEWHERE_FINDINGS`, or `OTHER_FINDINGS`.

The run fails when a host has other findings than its tables, and the report names the difference.
xchg comes from the commit pinned in `tools/xchg.json`, fetched once into the user cache.
`XCHG_HOME` selects a local checkout instead, for development. The `xchg` field of the report
names the pinned commit or the override.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import asdict, dataclass
from enum import Enum, auto
from pathlib import Path
from typing import TypeGuard

from xchg_ir import Harness
from xchg_project import Output, Run, XchgError, checkout, describe, launch, prepare, project

ROOT = Path(__file__).resolve().parent.parent
USAGE = "Use xchg_check.py without arguments"
# The finding codes that `xchg check` reports for the published tree of each host, in its order.
CHECK_FINDINGS: dict[Harness, tuple[str, ...]] = {
    Harness.CODEX: (),
    Harness.GITHUB_COPILOT: (),
    Harness.AMP: (),
    Harness.PI: (),
    Harness.CLAUDE: (),
}


@dataclass(frozen=True)
class Finding:
    """One value of a published tree that xchg reports."""

    plugin: str
    code: str
    subject: str
    detail: str

    def to_json(self) -> dict[str, str]:
        return asdict(self)


class FindingKind(Enum):
    """What a finding is about. Every finding has exactly one kind, and every kind has a gate."""

    HOOK = auto()
    PRELOAD = auto()
    AGENT = auto()
    ELSEWHERE = auto()
    OTHER = auto()


ELSEWHERE = re.compile(
    r"The IR gives \S+ at this path only to [a-z]+|No [a-z]+ field holds this (?:amp|pi) value"
)


# What the extension of xchg reads in a Pi package.
PI_EXTENSION = "xchg/plugin.json"


def kind_of(finding: Finding) -> FindingKind:
    """The kind of a finding. It selects the table to compare with, so each answer is compared.

    xchg names a hook by its file, which is `hooks.json` or is below `hooks/`, or by a `hooks` field.
    It names the file of the Pi extension only for what it says about hooks.
    It says `preloads` in the detail of each finding about preloaded skills. It names an agent by
    its source file, in the subject or, when the host gets another file, in the detail. The file
    `agents/openai.yaml` of a skill is about no agent. A value that
    the IR states for another host alone is in the details that `ELSEWHERE` matches.
    """
    if ELSEWHERE.fullmatch(finding.detail):
        return FindingKind.ELSEWHERE
    if "hooks" in finding.subject or finding.subject == PI_EXTENSION:
        return FindingKind.HOOK
    if "preloads" in finding.detail:
        return FindingKind.PRELOAD
    if finding.subject.startswith("skills/"):
        return FindingKind.OTHER
    if "agents/" in finding.subject or "agents/" in finding.detail:
        return FindingKind.AGENT
    return FindingKind.OTHER


# How a finding counts the hooks of each authored file.
HOOKS = {
    "agent-conduct-context": "this hook",
    "generated-edit-guard": "this hook",
    "skill-route": "these 2 hooks",
}


def _dropped_hooks(reason: str) -> tuple[Finding, ...]:
    """What xchg reports for a host that runs no hook of a plugin."""
    return tuple(
        Finding(
            "software-engineering",
            "DROPPED",
            f"hooks/{name}.hooks.json",
            f"{reason}, so no file there has {hooks}",
        )
        for name, hooks in HOOKS.items()
    )


def _run_by_pi(binding: str, status: str) -> Finding:
    """What xchg reports for a hook before a tool that the extension of xchg runs on Pi."""
    return Finding(
        "software-engineering",
        "REWRITTEN",
        f"hooks/{binding}",
        "TOOLS_NOT_PROVEN NOT_STATED to EXACT: the hook can start for other tools; "
        f'STATUS_NOT_ALWAYS_SHOWN "{status}": '
        "the target shows no status message in its print and JSON modes; "
        "FAILURE_BLOCKS EXIT_1_ABSENT_TIMEOUT_OR_SIGNAL: a hook that exits with 1, runs out of time, "
        "is killed, or has no command to start blocks the tool call on the target and not on the "
        "source, and no run covers another exit code or too much output",
    )


# What the projection to each host reports about hooks: a change here is a change in delivery.
# This is code, so no regeneration can accept a lost hook.
HOOK_FINDINGS: dict[Harness, tuple[Finding, ...]] = {
    Harness.CODEX: (),
    Harness.GITHUB_COPILOT: (
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/agent-conduct-context.hooks.json:bindings[0]",
            "SOURCES_WIDENED STARTUP RESUME CLEAR COMPACT FORK to EVERY: "
            "the hook runs on every session source; "
            'STATUS_NOT_WRITTEN "Loading agent-conduct policy": '
            "the target shows no status message for the hook",
        ),
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/generated-edit-guard.hooks.json:bindings[0]",
            "TOOLS_NOT_PROVEN NOT_STATED to EXACT: the hook can start for other tools; "
            'STATUS_NOT_WRITTEN "Checking for edits to generated files": '
            "the target shows no status message for the hook; "
            "FAILURE_BLOCKS EXIT_1_ABSENT_OR_SIGNAL: a hook that exits with 1, is killed, or has no "
            "command to start blocks the tool call on the target and not on the source, and no run "
            "covers another exit code or too much output",
        ),
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/skill-route.hooks.json:bindings[0]",
            "TOOLS_NOT_PROVEN NOT_STATED to EXACT: the hook can start for other tools; "
            'STATUS_NOT_WRITTEN "Checking which skill governs the edit": '
            "the target shows no status message for the hook; "
            "FAILURE_BLOCKS EXIT_1_ABSENT_OR_SIGNAL: a hook that exits with 1, is killed, or has no "
            "command to start blocks the tool call on the target and not on the source, and no run "
            "covers another exit code or too much output",
        ),
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/skill-route.hooks.json:bindings[1]",
            "TOOLS_NOT_PROVEN NOT_STATED to EXACT: the hook can start for other tools; "
            'STATUS_NOT_WRITTEN "Checking which skill governs the command": '
            "the target shows no status message for the hook; "
            "FAILURE_BLOCKS EXIT_1_ABSENT_OR_SIGNAL: a hook that exits with 1, is killed, or has no "
            "command to start blocks the tool call on the target and not on the source, and no run "
            "covers another exit code or too much output",
        ),
    ),
    # Amp loads the instructions in process. It has nothing in place of the other two hooks.
    Harness.AMP: _dropped_hooks("amp registers no hook from a bundle"),
    Harness.PI: (
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/agent-conduct-context.hooks.json:bindings[0]",
            'STATUS_NOT_ALWAYS_SHOWN "Loading agent-conduct policy": '
            "the target shows no status message in its print and JSON modes",
        ),
        _run_by_pi(
            "generated-edit-guard.hooks.json:bindings[0]", "Checking for edits to generated files"
        ),
        _run_by_pi("skill-route.hooks.json:bindings[0]", "Checking which skill governs the edit"),
        _run_by_pi(
            "skill-route.hooks.json:bindings[1]", "Checking which skill governs the command"
        ),
        Finding(
            "software-engineering",
            "UNSUPPORTED",
            PI_EXTENSION,
            "A hook before a tool runs in the session, in a child process of it, and in each child "
            "whose profile xchg wrote for this plugin. A child of pi-subagents that runs in the "
            "process of the session loads no extension of its parent, so no hook of this plugin "
            "runs there for an agent of another plugin or package, such as the built-in 'worker'",
        ),
    ),
    Harness.CLAUDE: (
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/generated-edit-guard.hooks.json:bindings[0]",
            "TOOLS_NOT_PROVEN NOT_STATED to EXACT: the hook can start for other tools; "
            "FAILURE_NOT_MEASURED EXIT_1_ABSENT_TIMEOUT_OR_SIGNAL: a hook that exits with 1, runs out "
            "of time, is killed, or has no command to start does the same to the tool call on both "
            "sides, and no run covers another exit code or too much output",
        ),
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/skill-route.hooks.json:bindings[0]",
            "TOOLS_NOT_PROVEN NOT_STATED to EXACT: the hook can start for other tools; "
            "FAILURE_NOT_MEASURED EXIT_1_ABSENT_TIMEOUT_OR_SIGNAL: a hook that exits with 1, runs out "
            "of time, is killed, or has no command to start does the same to the tool call on both "
            "sides, and no run covers another exit code or too much output",
        ),
        # Claude Code has a PowerShell tool, and its matcher `Bash` leaves that tool out.
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/skill-route.hooks.json:bindings[1]",
            "TOOLS_NOT_PROVEN NOT_STATED to NARROWER: the hook can start for other tools; "
            "FAILURE_NOT_MEASURED EXIT_1_ABSENT_TIMEOUT_OR_SIGNAL: a hook that exits with 1, runs out "
            "of time, is killed, or has no command to start does the same to the tool call on both "
            "sides, and no run covers another exit code or too much output",
        ),
    ),
}


# The skills that each agent with a list preloads.
PRELOADED = {
    "delivery-steward": "pull-request-lifecycle, github-ci-operations",
    "impact-scout": "semantic-ratchet",
    "proof-reviewer": "tdd, type-driven-design",
    "slice-owner": "tdd, type-driven-design",
}


def _lost_preloads(reason: str) -> tuple[Finding, ...]:
    """What xchg reports for a host file without a field for the skills that an agent preloads."""
    return tuple(
        Finding(
            "software-engineering",
            "DROPPED",
            f"agents/{agent}.agent.md",
            f"Agent '{agent}' preloads {skills}: {reason}",
        )
        for agent, skills in PRELOADED.items()
    )


def _named_preloads() -> tuple[Finding, ...]:
    """What xchg reports for a child profile of Pi, which names each skill but not its text."""
    return tuple(
        Finding(
            "software-engineering",
            "UNSUPPORTED",
            f"subagents/{agent}.md",
            f"Agent '{agent}' preloads {skills}: in pi-subagents the agent starts with the name, "
            "description, and location of each skill, and it must read the text itself",
        )
        for agent, skills in PRELOADED.items()
    )


# What the projection to each host reports about the skills that an agent preloads. Each agent with
# a list also names its skills in its instructions, for the hosts that lose the list.
PRELOAD_FINDINGS: dict[Harness, tuple[Finding, ...]] = {
    Harness.CODEX: _lost_preloads("xchg knows no codex field for this list"),
    # These two read the list from the header of the agent file, which states it.
    Harness.GITHUB_COPILOT: (),
    Harness.CLAUDE: (),
    Harness.AMP: _lost_preloads("xchg knows no amp field for this list"),
    Harness.PI: (
        *_lost_preloads("a Pi prompt has no field for this list"),
        *_named_preloads(),
    ),
}


# The plugin of each agent, by the name of the agent.
AGENT_PLUGINS = {
    "openapi-contract-rater": "developer-tooling",
    "schema-type-enforcer": "developer-tooling",
    "delivery-steward": "software-engineering",
    "impact-scout": "software-engineering",
    "proof-reviewer": "software-engineering",
    "slice-owner": "software-engineering",
}
# The agents with a role in the authored `delegation`. No host reads this key.
ROLE_AGENTS = ("delivery-steward", "impact-scout", "proof-reviewer", "slice-owner")


def _unregistered_in_amp() -> tuple[Finding, ...]:
    """What xchg reports for Amp, whose bundles hold an agent file but do not register it."""
    return tuple(
        Finding(
            plugin,
            "REFERENCE_ONLY",
            f"agents/{agent}.agent.md",
            "Amp bundles do not register AGENT components",
        )
        for agent, plugin in AGENT_PLUGINS.items()
    )


def _unregistered_in_codex() -> tuple[Finding, ...]:
    """What xchg reports for each agent, whose file it writes in the form that Codex reads."""
    return tuple(
        Finding(
            plugin,
            "REFERENCE_ONLY",
            f"agents/{agent}.agent.md",
            f"Codex registers no agent from a plugin. 'agents/{agent}.agent.toml' is the agent "
            "file that Codex reads, and Codex registers it from $CODEX_HOME/agents/ or from "
            ".codex/agents/ of a trusted project",
        )
        for agent, plugin in AGENT_PLUGINS.items()
    )


def _unwritten_role(agent: str, path: str, host: str) -> Finding:
    """What xchg reports for the authored `delegation`, which is no key of any host."""
    return Finding(
        "software-engineering",
        "DROPPED",
        path,
        f"Agent '{agent}' has the key 'delegation' of codex, which xchg does not write for {host}",
    )


# The tools that each agent with a role may use.
LIMITS = {
    "delivery-steward": "READ, SEARCH, FILE_EDIT, SHELL",
    "impact-scout": "READ, SEARCH",
    "proof-reviewer": "READ, SEARCH",
    "slice-owner": "READ, SEARCH, FILE_EDIT, SHELL",
}


def _unlimited_tools(reason: str) -> tuple[Finding, ...]:
    """What xchg reports for a host file without a field for the tools that an agent may use."""
    return tuple(
        Finding(
            "software-engineering",
            "DROPPED",
            f"agents/{agent}.agent.md",
            f"Agent '{agent}' may use only {tools}: {reason}",
        )
        for agent, tools in LIMITS.items()
    )


def _unlimited_host(host: str) -> tuple[Finding, ...]:
    """What xchg reports for a host that has no field for the tools of an agent."""
    return _unlimited_tools(
        f"xchg knows no {host} field for the tools, so the agent gets every tool on {host}"
    )


def _pi_prompts() -> tuple[Finding, ...]:
    """What xchg reports for the prompt of each agent, which runs in the session of the user."""
    return tuple(
        Finding(
            plugin,
            "REWRITTEN",
            f"prompts/slopsentral-{agent}.md",
            f"Converted agents/{agent}.agent.md to a Pi prompt that keeps only its description",
        )
        for agent, plugin in AGENT_PLUGINS.items()
    )


def _pi_profiles() -> tuple[Finding, ...]:
    """What xchg reports for the child profile of each agent with a role. It states every tool."""
    profiles = {
        "delivery-steward": "read, grep, find, ls, edit, write, bash",
        "impact-scout": "read, grep, find, ls",
        "proof-reviewer": "read, grep, find, ls",
        "slice-owner": "read, grep, find, ls, edit, write, bash",
    }
    return tuple(
        Finding(
            "software-engineering",
            "REWRITTEN",
            f"subagents/{agent}.md",
            f"Converted agents/{agent}.agent.md to a profile for the pi-subagents package, "
            f"in which the agent has only {tools}; Pi without that package has only the prompt",
        )
        for agent, tools in profiles.items()
    )


def _connected_apps(host: str) -> tuple[Finding, ...]:
    """What xchg reports for a host that has no field that turns app connectors off."""
    return tuple(
        Finding(
            "software-engineering",
            "DROPPED",
            f"agents/{agent}.agent.md",
            f"Agent '{agent}' has app connectors off: xchg knows no {host} field for that, "
            f"so no file states it for {host}",
        )
        for agent in ROLE_AGENTS
    )


def _written_headers(host: str) -> tuple[Finding, ...]:
    """What xchg reports for each agent with a role, whose header it writes for this host.

    The file leaves the authored `delegation` out. Its tool limit is in the `tools` line, which xchg
    writes from the IR.
    """
    return tuple(
        finding
        for agent in ROLE_AGENTS
        for finding in (
            Finding(
                "software-engineering",
                "REWRITTEN",
                f"agents/{agent}.agent.md",
                "Wrote the header of the agent from the IR, "
                "because the file did not state the same tools",
            ),
            _unwritten_role(agent, f"agents/{agent}.agent.md", host),
        )
    )


# What the projection to each host reports about an agent, apart from its preloaded skills.
AGENT_FINDINGS: dict[Harness, tuple[Finding, ...]] = {
    Harness.CODEX: (
        *_unregistered_in_codex(),
        *_unlimited_host("codex"),
        *(_unwritten_role(agent, f"agents/{agent}.agent.md", "codex") for agent in ROLE_AGENTS),
    ),
    Harness.GITHUB_COPILOT: (
        *_written_headers("copilot"),
        *_connected_apps("copilot"),
    ),
    Harness.AMP: (
        *_unregistered_in_amp(),
        *_unlimited_host("amp"),
        *_connected_apps("amp"),
    ),
    # The prompt of an agent has every tool of the session. Its child profile has the limit.
    Harness.PI: (
        *_pi_prompts(),
        *_pi_profiles(),
        *_unlimited_tools(
            "a Pi prompt has no field for the tools, "
            "so the prompt runs with every tool of the session"
        ),
        *_connected_apps("pi"),
    ),
    Harness.CLAUDE: (*_written_headers("claude"), *_connected_apps("claude")),
}


def _unregistered_instructions(registry: str) -> tuple[Finding, ...]:
    """What xchg reports for a host whose plugins do not register an instruction file."""
    return _instructions(f"{registry} do not register INSTRUCTION components")


def _instructions(detail: str) -> tuple[Finding, ...]:
    """What xchg reports for each instruction file that only the context hook delivers."""
    return tuple(
        Finding("software-engineering", "REFERENCE_ONLY", f"instructions/{instruction}.md", detail)
        for instruction in ("agent-conduct", "type-driven-design")
    )


# The plugins of the catalog, which all state the same fields.
PLUGINS = (
    "developer-tooling",
    "intellij-plugin-development",
    "kotlin-engineering",
    "repository-knowledge",
    "software-engineering",
)
# The fields of a `presentation` that only Codex shows.
CODEX_LOOK = ("brandColor", "defaultPrompts", "privacyPolicy", "termsOfService")


def _unshown(host: str, *fields: str) -> tuple[Finding, ...]:
    """What xchg reports for the fields of each `presentation` that a host does not show."""
    return tuple(
        Finding(plugin, "DROPPED", f"presentation.{field}", f"No {host} field holds this value")
        for plugin in PLUGINS
        for field in fields
    )


def _each(code: str, subject: str, detail: str) -> tuple[Finding, ...]:
    """What xchg reports once for each plugin."""
    return tuple(Finding(plugin, code, subject, detail) for plugin in PLUGINS)


# The skills whose plugin states how they look.
SHOWN_SKILLS = (
    ("developer-tooling", "skills/cli-creator"),
    ("kotlin-engineering", "skills/kotlin-review"),
    ("software-engineering", "skills/semantic-ratchet"),
)


def _looks(host: str) -> tuple[Finding, ...]:
    """What xchg reports for a host that lists no skill with a name, a description, and a prompt of its own."""
    fields = "display_name, short_description, default_prompt"
    detail = f"No {host} list shows {fields} of a skill"
    return tuple(Finding(plugin, "DROPPED", skill, detail) for plugin, skill in SHOWN_SKILLS)


# The skills that only the user may start.
EXPLICIT_SKILLS = (
    ("kotlin-engineering", "skills/kotlin-gradle-validation"),
    ("repository-knowledge", "skills/technical-writing"),
)


def _policy(file: str) -> tuple[Finding, ...]:
    """What xchg reports for the file in which a host reads that only the user may start a skill."""
    detail = "States the skill's invocation policy as EXPLICIT_ONLY"
    return tuple(
        Finding(plugin, "REWRITTEN", f"{skill}/{file}", detail) for plugin, skill in EXPLICIT_SKILLS
    )


# The files that the IR gives to Amp alone: the source, and the path in the plugin.
AMP_FILES = (
    ("source/hooks/amp/instruction-context.mjs", "hooks/instruction-context.mjs"),
    ("source/hooks/amp/context.json", "instructions/context.json"),
)


def _for_amp(host: str) -> tuple[Finding, ...]:
    """What xchg reports for a host that gets nothing that the IR states for Amp alone."""
    detail = f"No {host} field holds this amp value"
    return (
        *_each("DROPPED", "amp.entrypoint.skillResultGuidance", detail),
        Finding("software-engineering", "DROPPED", "amp.entrypoint.instructionLoader", detail),
        *(
            Finding(
                "software-engineering",
                "DROPPED",
                path,
                f"The IR gives {source} at this path only to amp",
            )
            for source, path in AMP_FILES
        ),
    )


def _for_pi(host: str) -> tuple[Finding, ...]:
    """What xchg reports for a host that gets nothing that the IR states for Pi alone."""
    detail = f"No {host} field holds this pi value"
    return (
        Finding("", "DROPPED", "pi.package.engines", detail),
        *_each("DROPPED", "pi.package.engines", detail),
        Finding("software-engineering", "DROPPED", "pi.entrypoint.instructions", detail),
    )


# What the one IR states for another host. A host that gets such a value would lose its finding here.
ELSEWHERE_FINDINGS: dict[Harness, tuple[Finding, ...]] = {
    Harness.CODEX: (*_for_amp("codex"), *_for_pi("codex")),
    Harness.GITHUB_COPILOT: (*_for_amp("copilot"), *_for_pi("copilot")),
    Harness.AMP: _for_pi("amp"),
    Harness.PI: _for_amp("pi"),
    Harness.CLAUDE: (*_for_amp("claude"), *_for_pi("claude")),
}


# Every finding that is about no hook, preloaded skill, agent, or value of another host. A finding of a new sort has this
# kind, and it fails the run until this table states it.
OTHER_FINDINGS: dict[Harness, tuple[Finding, ...]] = {
    Harness.CODEX: (
        Finding("", "DROPPED", "description", "Codex marketplaces have no such field"),
        Finding("", "DROPPED", "owner", "Codex marketplaces have no such field"),
        Finding("", "DERIVED", "interface.displayName", "Title-cased marketplace name"),
        *_each("DERIVED", "entry.policy", "Codex default policy"),
        *_each("DERIVED", "manifest.interface", "From shared metadata"),
        *(
            Finding(plugin, "DERIVED", f"{skill}/agents/openai.yaml", "States how the skill looks")
            for plugin, skill in SHOWN_SKILLS
        ),
        *_policy("agents/openai.yaml"),
        *_unregistered_instructions("Codex plugins"),
    ),
    Harness.GITHUB_COPILOT: (
        *_unregistered_instructions("Copilot plugins here"),
        *_unshown("copilot", "displayName", *CODEX_LOOK),
        *_looks("copilot"),
        *_policy("SKILL.md"),
    ),
    Harness.AMP: (
        Finding("", "DROPPED", "description", "Amp catalogs have no such field"),
        Finding("", "DROPPED", "owner", "Amp catalogs have no such field"),
        *(
            finding
            for field in ("author", "homepage", "keywords", "license")
            for finding in _each("DROPPED", field, "Amp bundles have no such field")
        ),
        *_unshown("amp", "displayName", "category", *CODEX_LOOK),
        *_looks("amp"),
        *_policy("SKILL.md"),
    ),
    Harness.PI: (
        Finding("", "DROPPED", "owner", "Pi catalogs have no such field"),
        *_instructions(
            "The extension does not add this text, because extensions.pi.entrypoint.instructions "
            "says that a SESSION_START hook of the plugin delivers it"
        ),
        *_unshown("pi", "displayName", "category", *CODEX_LOOK),
        *_looks("pi"),
        *_policy("SKILL.md"),
    ),
    Harness.CLAUDE: (
        *_unregistered_instructions("Claude plugins"),
        *_unshown("claude", *CODEX_LOOK),
        *_looks("claude"),
        *_policy("SKILL.md"),
    ),
}


@dataclass(frozen=True)
class Gate:
    """The expected findings of one kind, and how the report names a difference from them."""

    table: dict[Harness, tuple[Finding, ...]]
    report_type: str
    field: str


def gate(kind: FindingKind) -> Gate:
    match kind:
        case FindingKind.HOOK:
            return Gate(HOOK_FINDINGS, "HOOK_FINDINGS_CHANGED", "changedHooks")
        case FindingKind.PRELOAD:
            return Gate(PRELOAD_FINDINGS, "PRELOAD_FINDINGS_CHANGED", "changedPreloads")
        case FindingKind.AGENT:
            return Gate(AGENT_FINDINGS, "AGENT_FINDINGS_CHANGED", "changedAgents")
        case FindingKind.ELSEWHERE:
            return Gate(ELSEWHERE_FINDINGS, "ELSEWHERE_FINDINGS_CHANGED", "changedElsewhere")
        case FindingKind.OTHER:
            return Gate(OTHER_FINDINGS, "OTHER_FINDINGS_CHANGED", "changedOthers")


@dataclass(frozen=True)
class Checked:
    """xchg projected the tree back unchanged."""

    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class Rejected:
    """xchg stopped with an error status; `diagnostic` is what it wrote to stderr."""

    diagnostic: str


@dataclass(frozen=True)
class Malformed:
    """xchg reported success, but its output is not a `CHECKED` report."""

    fault: str


type CheckOutcome = Checked | Rejected | Malformed


def mapping(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def sequence(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def parse_check(result: subprocess.CompletedProcess[str]) -> CheckOutcome:
    """Read the outcome of one `xchg check` process."""
    if result.returncode:
        return Rejected(result.stderr.strip())
    return parse_report(result.stdout)


def parse_report(output: str) -> Checked | Malformed:
    try:
        report: object = json.loads(output)
    except json.JSONDecodeError as error:
        return Malformed(f"it is not JSON: {error}")
    if not mapping(report):
        return Malformed("it is not an object")
    if report.get("type") != "CHECKED":
        return Malformed(f"its type is not CHECKED: {report.get('type')!r}")
    items = report.get("findings")
    if not sequence(items):
        return Malformed("findings is not a list")
    findings = parse_findings(items)
    return findings if isinstance(findings, Malformed) else Checked(findings)


def parse_findings(items: list[object]) -> tuple[Finding, ...] | Malformed:
    findings: list[Finding] = []
    for index, item in enumerate(items):
        finding = parse_finding(item)
        if finding is None:
            return Malformed(f"findings[{index}] is not a finding")
        findings.append(finding)
    return tuple(findings)


def parse_finding(value: object) -> Finding | None:
    if not mapping(value):
        return None
    plugin, code = value.get("plugin"), value.get("code")
    subject, detail = value.get("subject"), value.get("detail")
    if (
        isinstance(plugin, str)
        and isinstance(code, str)
        and isinstance(subject, str)
        and isinstance(detail, str)
    ):
        return Finding(plugin, code, subject, detail)
    return None


def check(harness: Harness, home: Path, source: Path) -> tuple[Finding, ...]:
    """Return the findings of `xchg check` for the tree at `source`; no other outcome has any."""
    outcome = parse_check(
        launch(home, "check", "--from", harness.xchg_host, "--source", str(source))
    )
    match outcome:
        case Checked(findings):
            return findings
        case Rejected(diagnostic):
            message = f"xchg check rejected {harness}: {diagnostic}"
        case Malformed(fault):
            message = f"xchg check of {harness} is malformed: {fault}"
    raise XchgError(message)


def changed_checks(checks: dict[Harness, tuple[Finding, ...]]) -> dict[Harness, list[str]]:
    """The observed finding codes of each host whose codes differ from `CHECK_FINDINGS`."""
    codes = {harness: [finding.code for finding in found] for harness, found in checks.items()}
    return {h: found for h, found in codes.items() if found != list(CHECK_FINDINGS[h])}


@dataclass(frozen=True)
class FindingChange:
    """How the findings of one host differ from its table; at least one is not empty."""

    missing: tuple[Finding, ...]
    unexpected: tuple[Finding, ...]

    def to_json(self) -> dict[str, list[dict[str, str]]]:
        return {
            "missing": [finding.to_json() for finding in self.missing],
            "unexpected": [finding.to_json() for finding in self.unexpected],
        }


def changed_findings(
    projected: dict[Harness, tuple[Finding, ...]],
) -> dict[FindingKind, dict[Harness, FindingChange]]:
    """For each kind, the hosts whose projection reports other findings than the table states."""
    return {
        kind: _changes(
            gate(kind).table,
            {h: tuple(f for f in found if kind_of(f) is kind) for h, found in projected.items()},
        )
        for kind in FindingKind
    }


def _changes(
    table: dict[Harness, tuple[Finding, ...]], found: dict[Harness, tuple[Finding, ...]]
) -> dict[Harness, FindingChange]:
    changes: dict[Harness, FindingChange] = {}
    for harness, findings in found.items():
        expected, observed = Counter(table[harness]), Counter(findings)
        if expected != observed:
            changes[harness] = FindingChange(
                tuple((expected - observed).elements()), tuple((observed - expected).elements())
            )
    return changes


def report_projection(harness: Harness, run: Run, out: Output) -> tuple[Finding, ...]:
    """Write the tree of one harness to `out`, and return what xchg reports about it."""
    findings = parse_findings(project(harness, run, out))
    if isinstance(findings, Malformed):
        message = f"xchg project of {harness} is malformed: {findings.fault}"
        raise XchgError(message)
    return findings


@dataclass(frozen=True)
class Examined:
    """One harness: xchg's projection findings, and the check findings of its published tree."""

    findings: tuple[Finding, ...]
    checked: tuple[Finding, ...]


def examine(harness: Harness, run: Run) -> Examined:
    """Project one harness, and check the tree that it publishes."""
    out = Output(run.repository, run.scratch / harness)
    findings = report_projection(harness, run, out)
    return Examined(findings, check(harness, run.xchg.home, out.path))


def main(argv: list[str]) -> int:
    if argv:
        print(USAGE, file=sys.stderr)
        return 2
    ran: dict[str, object] = {}
    try:
        xchg = checkout()
        ran = {"xchg": describe(xchg)}
        with tempfile.TemporaryDirectory(prefix="slopsentral-check-") as temporary:
            run = prepare(ROOT, Path(temporary).resolve(), xchg)
            examined = {harness: examine(harness, run) for harness in Harness}
    except (XchgError, OSError, subprocess.SubprocessError) as error:
        print(json.dumps({"type": "CHECK_FAILED", **ran, "message": str(error)}), file=sys.stderr)
        return 1
    checks = {harness: result.checked for harness, result in examined.items()}
    changed = changed_checks(checks)
    projected = {harness: result.findings for harness, result in examined.items()}
    differences = [
        (gate(kind), changes) for kind, changes in changed_findings(projected).items() if changes
    ]
    checked = "CHECK_CHANGED" if changed else "FINDINGS_MATCHED"
    report: dict[str, object] = {
        "type": next((found.report_type for found, _ in differences), checked),
        **ran,
        "findings": {
            h: [finding.to_json() for finding in result.findings] for h, result in examined.items()
        },
        "checks": {h: [finding.to_json() for finding in found] for h, found in checks.items()},
    }
    if changed:
        report["changedChecks"] = {
            h: {"expected": list(CHECK_FINDINGS[h]), "observed": codes}
            for h, codes in changed.items()
        }
    for found, changes in differences:
        report[found.field] = {h: change.to_json() for h, change in changes.items()}
    print(json.dumps(report, indent=2))
    return 1 if changed or differences else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
