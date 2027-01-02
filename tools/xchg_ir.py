"""Translate the validated source graph into one xchg IR for every host.

xchg owns host layouts, manifests, payload copies, hook-format translation,
entrypoints, and the lock. Slopsentral keeps the Pi hook runtime and the instruction
loader of Pi and Amp. Each is an authored file that the IR gives to those hosts only.

`test_published_manifests.py` holds the manifest values of a small plugin for each host.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import TYPE_CHECKING, Literal, TypeGuard

if TYPE_CHECKING:
    from collections.abc import Mapping

type Json = None | bool | int | float | str | list[Json] | dict[str, Json]
type JsonObject = dict[str, Json]
type Role = Literal["read-only", "writer"]


class Harness(StrEnum):
    """Every host that Slopsentral publishes for, by the name that its commands use."""

    CODEX = "codex"
    GITHUB_COPILOT = "github-copilot"
    AMP = "amp"
    PI = "pi"
    CLAUDE = "claude"

    @property
    def xchg_host(self) -> str:
        """The name that xchg gives this host."""
        match self:
            case Harness.GITHUB_COPILOT:
                return "copilot"
            case Harness.CODEX | Harness.AMP | Harness.PI | Harness.CLAUDE:
                return self.value


# The schema version of the IR that the xchg commit in `tools/xchg.json` reads.
IR_VERSION = 9
LICENSE = "UNLICENSED"
PRELOAD_ITEM = re.compile(r"  - (?P<skill>[a-z][a-z0-9]*(?:-[a-z0-9]+)*)")
# A line that can belong to a preload list in another form.
PRELOAD_LINE = re.compile(r" *(?:-|[\"']?skills\b)")
PRELOAD_FORM = (
    "PRELOAD_FORM: write `skills:` once, then each skill on a line of its own, as `  - name`"
)
# The names that some YAML parser reads as a boolean or as null.
PRELOAD_WORDS = frozenset({"true", "false", "null", "yes", "no", "on", "off", "y", "n"})
PI_PACKAGE: JsonObject = {"engines": {"node": ">=22.19.0"}}
# Pi and Amp load instructions in process through this module; it applies the same
# rules as hooks/inject-instruction-context.py.
INSTRUCTION_LOADER = ("source/hooks/pi/instruction-context.mjs", "hooks/instruction-context.mjs")
# The loader reads here that the plugin includes the user's own instruction file.
USER_INSTRUCTIONS = ("source/hooks/pi/context.json", "instructions/context.json")
PI_RUNTIME = (
    ("source/hooks/pi/adapter.ts", "hooks/pi-adapter.ts"),
    ("source/hooks/pi/controls.ts", "hooks/controls.ts"),
    INSTRUCTION_LOADER,
)
AMP_GUIDANCE = (
    "Amp global plugins can lose bundled scripts' executable permissions. When a\n"
    "skill documents a direct script command, read its shebang and invoke that\n"
    "interpreter explicitly with the absolute script path and original arguments.\n"
    "Preserve interpreter flags: for `#!/usr/bin/env -S uv run --locked --script`,\n"
    "use `uv run --locked --script <script-path> ...`; for `#!/usr/bin/env python3`,\n"
    "use `python3 <script-path> ...`. Do not chmod or edit installed plugin caches."
)


class ModelError(ValueError):
    """The source-graph model does not have the shape this emitter reads."""


def _record(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def _items(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def record(value: object) -> dict[str, object]:
    if not _record(value):
        raise ModelError(value)
    return value


def items(value: object) -> list[object]:
    if not _items(value):
        raise ModelError(value)
    return value


def records(value: object) -> list[dict[str, object]]:
    return [record(item) for item in items(value)]


def string(value: object) -> str:
    if not isinstance(value, str):
        raise ModelError(value)
    return value


def strings(value: object) -> list[str]:
    return [string(item) for item in items(value)]


def json_value(value: object) -> Json:
    """Admit a JSON-shaped model value into the typed JSON alias."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if _items(value):
        return [json_value(item) for item in value]
    return {key: json_value(item) for key, item in record(value).items()}


def keywords(plugin: dict[str, object]) -> list[str]:
    return sorted({string(plugin["name"]), *strings(plugin["tags"])})


def basename(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def target(ref: dict[str, object]) -> str:
    """Where a reference lands inside its plugin, as `referenceTarget` places it."""
    kind, name, source = string(ref["type"]), string(ref["name"]), string(ref["sourcePath"])
    if kind == "SKILL":
        return "skills/" + name
    if kind == "RESOURCE":
        return source.removeprefix("source/")
    if kind == "AGENT":
        return "agents/" + basename(source)
    if kind == "INSTRUCTION":
        return "instructions/" + name + "." + basename(source).split(".")[-1]
    return "hooks/" + name + ".hooks.json"


def refs(plugin: dict[str, object], kind: str) -> list[dict[str, object]]:
    return [r for r in records(plugin["references"]) if r["type"] == kind]


def commands(ref: dict[str, object]) -> list[str]:
    """The command of each binding of a hook. xchg reads every other field."""
    bindings = record(record(ref["hook"])["bindings"])["bindings"]
    return [string(binding["command"]) for binding in records(bindings)]


def agent_header(text: str) -> str:
    header, separator, _ = text.partition("\n---\n")
    if not header.startswith("---\n") or not separator:
        message = "Invalid agent frontmatter delimiters"
        raise ModelError(message)
    return header


@dataclass(frozen=True, slots=True)
class Frontmatter:
    """An agent's frontmatter: the keys with one line of text, and the skills that it preloads."""

    fields: dict[str, str]
    skills: tuple[str, ...]


def preloaded_skill(line: str) -> str | None:
    """The skill that one line of a preload list names."""
    item = PRELOAD_ITEM.fullmatch(line)
    return item["skill"] if item is not None and item["skill"] not in PRELOAD_WORDS else None


def frontmatter(text: str) -> Frontmatter:
    """Read an agent's frontmatter. `readAgentFrontmatter` in `frontmatter.mjs` reads the same form.

    `skills:` has one skill on each line below it, as xchg writes the list for a host.
    """
    header = agent_header(text)
    lines = header.removeprefix("---\n").split("\n")
    key = lines.index("skills:") if "skills:" in lines else len(lines)
    skills: list[str] = []
    for line in lines[key + 1 :]:
        skill = preloaded_skill(line)
        if skill is None:
            break
        skills.append(skill)
    if skills:
        del lines[key : key + 1 + len(skills)]
    return Frontmatter(_scalars(lines), tuple(skills))


def _scalars(lines: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if PRELOAD_LINE.match(line):
            message = f"Invalid agent frontmatter: `{line}` {PRELOAD_FORM}"
            raise ModelError(message)
        key, separator, raw = line.partition(":")
        if not separator or key not in {"name", "description", "delegation"} or key in values:
            message = f"Invalid agent frontmatter field: {key}"
            raise ModelError(message)
        value = raw.strip()
        if value.startswith('"'):
            value = string(json.loads(value))
        elif value.startswith("'") and value.endswith("'"):
            value = value[1:-1].replace("''", "'")
        values[key] = value
    return values


def delegation(ref: dict[str, object]) -> Role | None:
    role = frontmatter(string(ref["text"])).fields.get("delegation")
    if role is None or role in ("read-only", "writer"):
        return role
    message = f"Unknown delegation role: {role}"
    raise ModelError(message)


def user_instructions(plugin: dict[str, object]) -> bool:
    """Whether a context hook appends the user's file. Pi and Amp read `USER_INSTRUCTIONS`."""
    return any(
        " --user-instructions" in command
        for ref in refs(plugin, "HOOK")
        for command in commands(ref)
    )


def admit_to_pi(plugins: list[dict[str, object]]) -> None:
    """Refuse what one Pi package cannot hold, and what xchg would only report as a finding."""
    owners: set[str] = set()
    for plugin in plugins:
        for hook in (string(ref["name"]) for ref in refs(plugin, "HOOK")):
            if hook in owners:
                message = f"{hook}: Pi needs one owner for each hook"
                raise ModelError(message)
            owners.add(hook)


@dataclass(frozen=True, slots=True)
class GovernedAction:
    """One edit or command that a skill has the procedure for."""

    action: Literal["EDIT", "COMMAND"]
    pattern: str
    example: str


@dataclass(frozen=True, slots=True)
class SkillFacts:
    """What a skill's `skill.json` declares. Only `skill_facts` reads one."""

    invocation: Literal["IMPLICIT", "EXPLICIT_ONLY"]
    governs: tuple[GovernedAction, ...]

    def fields(self) -> JsonObject:
        """The facts as the fields of an xchg `SKILL` component."""
        return {
            "invocation": self.invocation,
            "governs": [
                {"action": item.action, "pattern": item.pattern, "example": item.example}
                for item in self.governs
            ],
        }


def skill_facts(sources: Mapping[str, bytes], skill: str) -> SkillFacts:
    """Read the sidecar of the skill at source path `skill`; an absent file is never a default.

    `tools/skill-facts.mjs` checks the patterns and the agreement with the host files.
    """
    path = skill + "/skill.json"
    data = sources.get(path)
    if data is None:
        message = f"{path} is missing"
        raise ModelError(message)
    try:
        return _skill_facts(json.loads(data))
    except (ModelError, UnicodeDecodeError, json.JSONDecodeError) as error:
        message = f"{path} is malformed: {error}"
        raise ModelError(message) from error


def _skill_facts(value: object) -> SkillFacts:
    raw = _exactly(value, {"type", "schemaVersion", "invocation", "governs"})
    version, invocation = raw["schemaVersion"], raw["invocation"]
    if raw["type"] != "SKILL_FACTS" or type(version) is not int or version != 1:
        message = "expected SKILL_FACTS schemaVersion 1"
        raise ModelError(message)
    if invocation not in ("IMPLICIT", "EXPLICIT_ONLY"):
        message = f"unknown invocation {invocation!r}"
        raise ModelError(message)
    return SkillFacts(invocation, tuple(_governed(item) for item in items(raw["governs"])))


def _governed(value: object) -> GovernedAction:
    raw = _exactly(value, {"action", "pattern", "example"})
    action = raw["action"]
    if action not in ("EDIT", "COMMAND"):
        message = f"unknown action {action!r}"
        raise ModelError(message)
    return GovernedAction(action, string(raw["pattern"]), string(raw["example"]))


def _exactly(value: object, fields: set[str]) -> dict[str, object]:
    raw = record(value)
    if raw.keys() != fields:
        message = f"expected the fields {sorted(fields)}, found {sorted(raw)}"
        raise ModelError(message)
    return raw


def component(kind: str, name: str, path: str, source: str) -> JsonObject:
    return {"kind": kind, "name": name, "path": path, "source": source}


class AgentTools(Enum):
    """The tools that an agent may use, as the `tools` of an xchg `AGENT` component."""

    EVERY = "EVERY"
    INSPECT = "INSPECT"
    """Only tools that read and search files."""
    CHANGE = "CHANGE"
    """Only tools that read, search and edit files and run shell commands."""

    def field(self) -> JsonObject:
        match self:
            case AgentTools.EVERY:
                return {"type": "EVERY"}
            case AgentTools.INSPECT:
                return {"type": "ONLY", "names": ["READ", "SEARCH"]}
            case AgentTools.CHANGE:
                return {"type": "ONLY", "names": ["READ", "SEARCH", "FILE_EDIT", "SHELL"]}


def role_tools(role: Role | None) -> AgentTools:
    """The tools that the authored role of an agent gives it."""
    match role:
        case None:
            return AgentTools.EVERY
        case "read-only":
            return AgentTools.INSPECT
        case "writer":
            return AgentTools.CHANGE


class AgentApps(Enum):
    """Whether an agent can use the app connectors of its session, such as one for GitHub.

    Each value is an `apps` of an xchg `AGENT` component.
    """

    HOST_DEFAULT = "HOST_DEFAULT"
    """The authored agent states nothing, so the host decides."""
    OFF = "OFF"
    """The agent uses none of them."""


def role_apps(role: Role | None) -> AgentApps:
    """What the authored role of an agent says about app connectors."""
    match role:
        case None:
            return AgentApps.HOST_DEFAULT
        case "read-only" | "writer":
            return AgentApps.OFF


def agent_component(ref: dict[str, object], path: str, source: str) -> JsonObject:
    """An `AGENT` component with the facts of the agent. No authored agent can name a model."""
    header = frontmatter(string(ref["text"]))
    role = delegation(ref)
    return component("AGENT", string(ref["name"]), path, source) | {
        "description": header.fields["description"],
        "tools": role_tools(role).field(),
        "model": {"type": "INHERIT"},
        "skills": list[Json](header.skills),
        "apps": role_apps(role).value,
    }


def admit_preloads(
    plugin: str,
    agent: str,
    skills: tuple[str, ...],
    composed: Mapping[str, Literal["IMPLICIT", "EXPLICIT_ONLY"]],
) -> None:
    """Refuse a preloaded skill by the rule of `tools/agent-preloads.mjs`, with its messages."""
    for index, skill in enumerate(skills):
        if skill in skills[:index]:
            message = (
                f"{plugin}: PRELOAD_REPEATED: agent {agent} of plugin {plugin} "
                f"preloads {skill} more than once"
            )
            raise ModelError(message)
        match composed.get(skill):
            case None:
                message = (
                    f"{plugin}: PRELOAD_NOT_COMPOSED: agent {agent} preloads {skill}, "
                    f"which is no skill of plugin {plugin}"
                )
                raise ModelError(message)
            case "EXPLICIT_ONLY":
                message = (
                    f"{plugin}: PRELOAD_EXPLICIT_ONLY: agent {agent} of plugin {plugin} "
                    f"preloads {skill}, whose skill.json declares EXPLICIT_ONLY"
                )
                raise ModelError(message)
            case "IMPLICIT":
                pass


def host_file(host: Harness, place: tuple[str, str]) -> JsonObject:
    """A support file that only this host gets, from its source to its path in the plugin."""
    source, path = place
    return {"path": path, "source": source, "host": host.xchg_host}


def runtime_files(plugin: dict[str, object]) -> list[Json]:
    """The authored modules with which Pi runs hooks, and Pi and Amp load instructions."""
    instructions = bool(refs(plugin, "INSTRUCTION"))
    context = (USER_INSTRUCTIONS,) if user_instructions(plugin) else ()
    pi = (*(PI_RUNTIME if instructions or refs(plugin, "HOOK") else ()), *context)
    amp = (*((INSTRUCTION_LOADER,) if instructions else ()), *context)
    return [
        *(host_file(Harness.PI, place) for place in pi),
        *(host_file(Harness.AMP, place) for place in amp),
    ]


def plugin_extensions(plugin: dict[str, object]) -> JsonObject:
    """What only one host reads. xchg writes each value for that host alone."""
    instructions = bool(refs(plugin, "INSTRUCTION"))
    amp: JsonObject = {"skillResultGuidance": AMP_GUIDANCE}
    pi: JsonObject = {"package": PI_PACKAGE}
    if instructions:
        amp["instructionLoader"] = INSTRUCTION_LOADER[1]
    if instructions or refs(plugin, "HOOK"):
        pi["entrypoint"] = {"runtime": PI_RUNTIME[0][1]}
    return {"amp": {"entrypoint": amp}, "pi": pi}


def ir(model: dict[str, object], sources: Mapping[str, bytes]) -> JsonObject:
    plugins = records(model["plugins"])
    admit_to_pi(plugins)
    return {
        "type": "XCHG_MARKETPLACE",
        "schemaVersion": IR_VERSION,
        "origin": "codex",
        "name": string(model["name"]),
        "owner": json_value(model["owner"]),
        "description": string(model["description"]),
        "provenance": {
            "sourceDigest": string(model["sourceSha"]),
            "generatedAt": string(model["generatedAt"]),
        },
        "extensions": {"pi": {"package": PI_PACKAGE}},
        "plugins": [plugin_ir(plugin, model["owner"], sources) for plugin in plugins],
    }


def plugin_ir(plugin: dict[str, object], owner: object, sources: Mapping[str, bytes]) -> JsonObject:
    components: list[Json] = []
    files: list[Json] = []
    references(plugin, sources, components, files)
    return {
        "name": string(plugin["name"]),
        "source": {"type": "COMPOSED"},
        "version": string(plugin["version"]),
        "description": string(plugin["description"]),
        "author": json_value(owner),
        "homepage": string(plugin["homepage"]),
        "license": LICENSE,
        "keywords": list[Json](keywords(plugin)),
        "presentation": json_value(plugin["presentation"]),
        "components": components,
        "files": files,
        "extensions": plugin_extensions(plugin),
    }


def references(
    plugin: dict[str, object],
    sources: Mapping[str, bytes],
    components: list[Json],
    files: list[Json],
) -> None:
    """Add each reference of the plugin to its components or its files."""
    name = string(plugin["name"])

    for ref in records(plugin["references"]):
        kind, source = string(ref["type"]), string(ref["sourcePath"])
        match kind:
            case "SKILL":
                skill = component(kind, string(ref["name"]), target(ref), source)
                skill |= skill_facts(sources, source).fields()
                if "presentation" in ref:
                    skill["presentation"] = json_value(ref["presentation"])
                components.append(skill)
            case "INSTRUCTION":
                components.append(component(kind, string(ref["name"]), target(ref), source))
            case "RESOURCE":
                files.append({"path": target(ref), "source": source})
            case "AGENT":
                components.append(admitted_agent(plugin, ref, sources))
            case "HOOK":
                pass  # Added below in the order of their paths.
            case _:
                message = f"{name}: unknown reference kind {kind}"
                raise ModelError(message)
    for ref in sorted(refs(plugin, "HOOK"), key=target):
        add_hook(ref, components, files)
    files.extend(runtime_files(plugin))
    if not components:
        raise ModelError(name)


def admitted_agent(
    plugin: dict[str, object], ref: dict[str, object], sources: Mapping[str, bytes]
) -> JsonObject:
    """The component of an agent, whose preloaded skills the plugin composes."""
    name = string(plugin["name"])
    agent = string(ref["name"])
    source = string(ref["sourcePath"])
    composed = {
        string(skill["name"]): skill_facts(sources, string(skill["sourcePath"])).invocation
        for skill in refs(plugin, "SKILL")
    }
    admit_preloads(name, agent, frontmatter(string(ref["text"])).skills, composed)
    return agent_component(ref, target(ref), source)


def add_hook(ref: dict[str, object], components: list[Json], files: list[Json]) -> None:
    """Every host gets the authored bindings. xchg writes the form of the host, or reports them."""
    components.append(
        {
            "kind": "HOOK_BINDINGS",
            "name": string(ref["name"]),
            "path": target(ref),
            "bindings": json_value(record(ref["hook"])["bindings"]),
        }
    )
    files.extend(
        {"path": support, "source": "source/" + support}
        for support in strings(ref.get("supportFiles", []))
    )


def emit(model: object, sources: Mapping[str, bytes]) -> JsonObject:
    """Return the IR that every host is projected from.

    `sources` holds the frozen source files by repository path; each skill's facts come from it.
    """
    return ir(record(model), sources)
