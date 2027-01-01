"""Translate the validated source graph into an xchg IR and Slopsentral's policy files.

xchg owns host layouts, manifests, payload copies, hook-format translation,
entrypoints, and the lock. Slopsentral keeps its policy: categories, brand colors,
default prompts, the `AGENTS.md` adapter, agent TOML, hook adapters with rooted
commands, hook metadata, Amp capabilities, and the Pi hook runtime. Each policy
file is written under `.xchg/<harness>/<plugin>/` in the frozen workspace and
reaches the plugin as a composed file.

`test_published_manifests.py` holds the manifest values of a small plugin for each host, and the
category and color of each catalog plugin. `test_xchg_ir.py` holds the whole text of `AGENTS.md`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import StrEnum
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


LICENSE = "UNLICENSED"
PRELOAD_ITEM = re.compile(r"  - (?P<skill>[a-z][a-z0-9]*(?:-[a-z0-9]+)*)")
# A line that can belong to a preload list in another form.
PRELOAD_LINE = re.compile(r" *(?:-|[\"']?skills\b)")
PRELOAD_FORM = (
    "PRELOAD_FORM: write `skills:` once, then each skill on a line of its own, as `  - name`"
)
# The names that some YAML parser reads as a boolean or as null.
PRELOAD_WORDS = frozenset({"true", "false", "null", "yes", "no", "on", "off", "y", "n"})
COMMAND_PATH = re.compile(r"\bhooks/[A-Za-z0-9_.-]+")
PI_ENGINES: JsonObject = {"node": ">=22.19.0"}
PI_EVENTS = {"SessionStart", "UserPromptSubmit", "Stop"}
# Pi and Amp load instructions in process through this module; it applies the same
# rules as hooks/inject-instruction-context.py.
INSTRUCTION_LOADER = ("source/hooks/pi/instruction-context.mjs", "hooks/instruction-context.mjs")
PI_RUNTIME = (
    ("source/hooks/pi/adapter.ts", "hooks/pi-adapter.ts"),
    ("source/hooks/pi/controls.ts", "hooks/controls.ts"),
    INSTRUCTION_LOADER,
)
ACRONYMS = {
    "api": "API",
    "ci": "CI",
    "cli": "CLI",
    "github": "GitHub",
    "json": "JSON",
    "pr": "PR",
    "prs": "PRs",
    "tdd": "TDD",
    "yaml": "YAML",
}
# The tags that select a category. An Engineering tag wins over a Coding tag.
ENGINEERING_TAGS = frozenset({"git", "github", "ci", "schemas", "audit", "governance"})
CODING_TAGS = frozenset({"kotlin", "testing"})
# The manifest links that an author states. Every other interface value is policy of this module.
INTERFACE_LINKS = frozenset({"websiteURL", "privacyPolicyURL", "termsOfServiceURL"})
AMP_GUIDANCE = (
    "Amp global plugins can lose bundled scripts' executable permissions. When a\n"
    "skill documents a direct script command, read its shebang and invoke that\n"
    "interpreter explicitly with the absolute script path and original arguments.\n"
    "Preserve interpreter flags: for `#!/usr/bin/env -S uv run --locked --script`,\n"
    "use `uv run --locked --script <script-path> ...`; for `#!/usr/bin/env python3`,\n"
    "use `python3 <script-path> ...`. Do not chmod or edit installed plugin caches."
)
AMP_CAPABILITIES: JsonObject = {
    "schemaVersion": 1,
    "skills": "REGISTERED",
    "instructions": "AGENT_START_CONTEXT",
    "agents": "REFERENCE_ONLY",
    "hooks": "REFERENCE_ONLY",
    "mcp": "REFERENCE_ONLY",
    "profiles": "UNSUPPORTED",
}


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


def encode(value: Json) -> bytes:
    """Slopsentral's JSON bytes: sorted keys, two-space indent, trailing newline."""
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def title(value: str) -> str:
    parts = [p for p in value.replace("_", "-").split("-") if p]
    return " ".join(ACRONYMS.get(p.lower(), p[:1].upper() + p[1:]) for p in parts)


def category(tags: list[str]) -> str:
    if any(t in ENGINEERING_TAGS for t in tags):
        return "Engineering"
    if any(t in CODING_TAGS for t in tags):
        return "Coding"
    return "Productivity"


def color(value: str) -> str:
    return {"Engineering": "#0F766E", "Coding": "#2563EB"}.get(value, "#7C3AED")


def keywords(plugin: dict[str, object]) -> list[str]:
    return sorted({string(plugin["name"]), *strings(plugin["tags"])})


def rewritten(command: str) -> str:
    return COMMAND_PATH.sub(lambda match: '"$PLUGIN_ROOT/' + match.group(0) + '"', command)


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
    return "hooks/" + basename(string(record(ref["hook"])["path"]))


def refs(plugin: dict[str, object], kind: str) -> list[dict[str, object]]:
    return [r for r in records(plugin["references"]) if r["type"] == kind]


def automatic(plugin: dict[str, object]) -> list[dict[str, object]]:
    hooks = [
        r
        for r in refs(plugin, "HOOK")
        if record(r["hook"]).get("codexActivation", "automatic") == "automatic"
    ]
    return sorted(hooks, key=target)


def adapter(ref: dict[str, object], *, root: bool) -> JsonObject:
    """The hook adapter document; `root` roots each `hooks/...` command path."""
    events: JsonObject = {}
    hooks = record(record(record(ref["hook"])["adapter"])["hooks"])
    for event, groups in hooks.items():
        rendered: list[Json] = []
        for group in records(groups):
            out: JsonObject = {}
            if group.get("matcher") is not None:
                out["matcher"] = string(group["matcher"])
            commands: list[Json] = []
            for command in records(group["hooks"]):
                item = {
                    key: json_value(value) for key, value in command.items() if value is not None
                }
                if root:
                    item["command"] = rewritten(string(command["command"]))
                commands.append(item)
            out["hooks"] = commands
            rendered.append(out)
        events[event] = rendered
    return {"hooks": events}


def split_agent(text: str) -> tuple[str, str]:
    header, separator, instructions = text.partition("\n---\n")
    if not header.startswith("---\n") or not separator:
        message = "Invalid agent frontmatter delimiters"
        raise ModelError(message)
    return header, instructions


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
    header, _ = split_agent(text)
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
        if (
            not separator
            or key not in {"name", "description", "model", "delegation"}
            or key in values
        ):
            message = f"Invalid agent frontmatter field: {key}"
            raise ModelError(message)
        value = raw.strip()
        if value.startswith('"'):
            value = string(json.loads(value))
        elif value.startswith("'") and value.endswith("'"):
            value = value[1:-1].replace("''", "'")
        values[key] = value
    return values


def body(text: str) -> str:
    _, instructions = split_agent(text)
    return instructions.strip() + "\n"


def delegation(ref: dict[str, object]) -> Role | None:
    role = frontmatter(string(ref["text"])).fields.get("delegation")
    if role is None or role in ("read-only", "writer"):
        return role
    message = f"Unknown delegation role: {role}"
    raise ModelError(message)


def has_children(plugin: dict[str, object]) -> bool:
    return any(delegation(ref) is not None for ref in refs(plugin, "AGENT"))


def pi_package(plugins: list[dict[str, object]], *, aggregate: bool) -> JsonObject:
    package: JsonObject = {"engines": PI_ENGINES}
    roots = sorted(
        "./" + (string(plugin["name"]) + "/" if aggregate else "") + "subagents"
        for plugin in plugins
        if has_children(plugin)
    )
    if roots:
        package["pi-subagents"] = {"agents": list[Json](roots)}
    return package


def child_profile(ref: dict[str, object], role: Role, *, pi: bool) -> bytes:
    """The profile of a child. Only Claude's states the preloaded skills; Pi's has no such field."""
    text = string(ref["text"])
    header = frontmatter(text)
    writer = role == "writer"
    if pi:
        tools = "read, grep, find, ls" + (", edit, write, bash" if writer else "")
        settings = (
            f"acceptanceRole: {role}\nsystemPromptMode: append\nallowNestedSubagents: false\n"
        )
    else:
        tools = "Read, Grep, Glob" + (", Edit, Write, Bash" if writer else "")
        listed = "".join(f"  - {skill}\n" for skill in header.skills)
        settings = f"skills:\n{listed}" if listed else ""
    return (
        f"---\nname: {header.fields['name']}\n"
        f"description: {json.dumps(header.fields['description'], ensure_ascii=False)}\n"
        f"tools: {tools}\n{settings}---\n" + body(text)
    ).encode()


def agent_toml(ref: dict[str, object]) -> bytes:
    """The profile for Codex. It has no field for the preloaded skills."""
    text = string(ref["text"])
    header = frontmatter(text).fields
    return (
        "name = " + json.dumps(header["name"], ensure_ascii=False) + "\n"
        "description = " + json.dumps(header["description"], ensure_ascii=False) + "\n"
        "developer_instructions = "
        + json.dumps(body(text), ensure_ascii=False)
        + "\n"
        + ("\n[features]\napps = false\n" if delegation(ref) else "")
    ).encode()


def section(plugin: dict[str, object], kind: str, heading: str) -> str:
    members = sorted(refs(plugin, kind), key=lambda r: string(r["sourcePath"]))
    if not members:
        return ""
    lines = [
        f"- `{string(r['name'])}`: `{target(r)}` (source: `{string(r['sourcePath'])}`)"
        for r in members
    ]
    return "## " + heading + "\n\n" + "\n".join(lines) + "\n\n"


def agents_index(plugin: dict[str, object]) -> bytes:
    name = string(plugin["name"])
    rule = (
        "Use the assigned profile and respect its tools and write scope."
        if has_children(plugin)
        else "Treat bundled agent profiles as review criteria or focused review passes."
    )
    text = (
        f"# {title(name)} Plugin Instructions\n\n"
        "## Scope\n\n"
        f"This generated adapter applies to the `{name}` plugin payload. Do not edit it directly; "
        "update the provider-neutral primitives or plugin manifest, then regenerate the marketplace output.\n\n"
        "## Runtime Boundary\n\n"
        "The source graph keeps skills, agent profiles, instructions, concepts, and hooks as independent "
        "primitives. This `AGENTS.md` adapts bundled agent and instruction primitives into a plain "
        "instruction file for runtimes that do not expose those primitive kinds directly.\n\n"
        "## Plugin Intent\n\n"
        f"{string(plugin['description'])}\n\n"
        "## Operating Rules\n\n"
        "- Treat this file as an adapter, not a new source of truth.\n"
        "- Use bundled skills for step-by-step workflows.\n"
        "- Apply bundled instructions as normative guidance when their scope matches the task.\n"
        f"- {rule}\n"
        "- Keep hook behavior in bundled hook files and runtime adapter configs.\n"
        "- When guidance conflicts with the target repository's nearest `AGENTS.md`, follow the "
        "target repository unless the user explicitly chooses this plugin's rule.\n\n"
        + section(plugin, "INSTRUCTION", "Instruction Primitives")
        + section(plugin, "AGENT", "Agent Profile Primitives")
        + section(plugin, "SKILL", "Skill Primitives")
        + section(plugin, "HOOK", "Hook Primitives")
    )
    return (text.rstrip() + "\n").encode()


def metadata(ref: dict[str, object]) -> bytes:
    def primitive(raw: dict[str, object], path: str) -> JsonObject:
        result: JsonObject = {
            "type": json_value(raw["type"]),
            "source": json_value(raw["source"]),
            "path": path,
            "name": json_value(raw["name"]),
        }
        depends = records(raw.get("dependsOn", []))
        if depends:
            result["dependsOn"] = [primitive(d, _primitive_target(d)) for d in depends]
        return result

    return encode(primitive(record(ref["hook"]), target(ref)))


def _primitive_target(raw: dict[str, object]) -> str:
    kind, name, path = string(raw["type"]), string(raw["name"]), string(raw["path"])
    if kind == "SKILL":
        return "skills/" + name
    if kind == "RESOURCE":
        return path
    if kind == "AGENT":
        return "agents/" + basename(path)
    if kind == "INSTRUCTION":
        return "instructions/" + name + "." + basename(path).split(".")[-1]
    return "hooks/" + name + ".hooks.json"


def user_instructions(plugin: dict[str, object]) -> bool:
    """Whether a context hook appends the user's file; in-process hosts read context.json."""
    for ref in refs(plugin, "HOOK"):
        for groups in record(record(record(ref["hook"])["adapter"])["hooks"]).values():
            for group in records(groups):
                for command in records(group["hooks"]):
                    if " --user-instructions" in string(command["command"]):
                        return True
    return False


def claude_active(plugin: dict[str, object]) -> list[dict[str, object]]:
    """Hooks a Claude Code installation runs: those declaring `claudeActivation: automatic`."""
    hooks = [
        r
        for r in refs(plugin, "HOOK")
        if record(r["hook"]).get("claudeActivation", "opt-in") == "automatic"
    ]
    return sorted(hooks, key=target)


def pi_active(plugin: dict[str, object]) -> list[dict[str, object]]:
    """Hooks that Pi runs. It loads context in process and receives only `PI_EVENTS`."""
    return [
        r
        for r in refs(plugin, "HOOK")
        if not string(r["name"]).endswith("-context")
        and set(record(record(record(r["hook"])["adapter"])["hooks"])) <= PI_EVENTS
    ]


def admit_to_pi(plugins: list[dict[str, object]]) -> None:
    """Refuse what one Pi package cannot hold, and what xchg would only report as a finding."""
    owners: set[str] = set()
    for plugin in plugins:
        if plugin.get("mcp") is not None:
            message = f"{string(plugin['name'])}: Pi cannot register MCP servers"
            raise ModelError(message)
        for hook in (string(ref["name"]) for ref in refs(plugin, "HOOK")):
            if hook in owners:
                message = f"{hook}: Pi needs one owner for each hook"
                raise ModelError(message)
            owners.add(hook)


def registered_hooks(harness: Harness, plugin: dict[str, object]) -> list[dict[str, object]]:
    """The hooks of a plugin that a host runs. Each other hook ships as a reference file."""
    match harness:
        case Harness.CODEX:
            return automatic(plugin)
        case Harness.GITHUB_COPILOT:
            return refs(plugin, "HOOK")
        case Harness.CLAUDE:
            return claude_active(plugin)
        case Harness.PI:
            return pi_active(plugin)
        case Harness.AMP:
            # An Amp bundle cannot register a hook; its entrypoint loads the instructions.
            return []


def installs_as_one_package(harness: Harness) -> bool:
    """Whether one package holds every plugin, so `admit_to_pi` must accept them together."""
    match harness:
        case Harness.PI:
            return True
        case Harness.CODEX | Harness.GITHUB_COPILOT | Harness.AMP | Harness.CLAUDE:
            return False


def ships_mcp(harness: Harness) -> bool:
    """Whether the `.mcp.json` of an admitted plugin is a component."""
    match harness:
        case Harness.GITHUB_COPILOT:
            return False
        # `admit_to_pi` refuses a plugin with MCP servers, so no such plugin of Pi gets here.
        case Harness.CODEX | Harness.AMP | Harness.PI | Harness.CLAUDE:
            return True


def roots_commands(harness: Harness) -> bool:
    """Whether a hook command names its script below `$PLUGIN_ROOT`."""
    match harness:
        case Harness.PI:
            return False
        case Harness.CODEX | Harness.GITHUB_COPILOT | Harness.AMP | Harness.CLAUDE:
            return True


def needs_hook_runtime(harness: Harness) -> bool:
    """Whether a plugin with hooks or instructions ships `PI_RUNTIME` to run them."""
    match harness:
        case Harness.PI:
            return True
        case Harness.CODEX | Harness.GITHUB_COPILOT | Harness.AMP | Harness.CLAUDE:
            return False


@dataclass(frozen=True, slots=True)
class ChildProfile:
    """One agent whose tools come from the role. Its header states the preloaded skills."""

    role: Role


@dataclass(frozen=True, slots=True)
class PromptAndChildProfile:
    """A prompt for the current session, the authored file, and a child profile.

    Neither the prompt nor the profile has a field for the preloaded skills. The IR gets a
    `COMMAND` in place of an `AGENT`, so xchg reports no lost list. The instructions name the skills.
    """

    role: Role


@dataclass(frozen=True, slots=True)
class Instructions:
    """The instructions without their header, so without the preloaded skills."""


@dataclass(frozen=True, slots=True)
class WithoutRole:
    """The authored file without its `delegation` line. It keeps the preloaded skills."""


@dataclass(frozen=True, slots=True)
class Authored:
    """The authored file, with the preloaded skills as the author states them."""


type AgentForm = ChildProfile | PromptAndChildProfile | Instructions | WithoutRole | Authored


def agent_form(harness: Harness, role: Role | None) -> AgentForm:
    """What a host gets for an agent. Each form with an `AGENT` component states the list there."""
    if role is None:
        return Authored()
    match harness:
        case Harness.CLAUDE:
            return ChildProfile(role)
        case Harness.PI:
            return PromptAndChildProfile(role)
        case Harness.CODEX:
            return Instructions()
        case Harness.GITHUB_COPILOT:
            return WithoutRole()
        case Harness.AMP:
            return Authored()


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


def agent_component(ref: dict[str, object], path: str, source: str) -> JsonObject:
    """An `AGENT` component, with the skills that the agent preloads."""
    skills = frontmatter(string(ref["text"])).skills
    return component("AGENT", string(ref["name"]), path, source) | {"skills": list[Json](skills)}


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


class Emitter:
    """Collect one harness's IR plugins and the policy files they compose."""

    def __init__(
        self, harness: Harness, model: dict[str, object], sources: Mapping[str, bytes]
    ) -> None:
        self.harness: Harness = harness
        self.model: dict[str, object] = model
        self.sources: Mapping[str, bytes] = sources
        self.generated: dict[str, bytes] = {}

    def policy(self, plugin: str, path: str, data: bytes) -> JsonObject:
        source = f".xchg/{self.harness}/{plugin}/{path}"
        self.generated[source] = data
        return {"path": path, "source": source}

    def ir(self) -> JsonObject:
        if installs_as_one_package(self.harness):
            admit_to_pi(records(self.model["plugins"]))
        owner = json_value(self.model["owner"])
        description = string(self.model["description"])
        market: JsonObject = {
            "type": "XCHG_MARKETPLACE",
            "schemaVersion": 3,
            "origin": "codex",
            "name": string(self.model["name"]),
            "owner": owner,
            "description": description,
            "provenance": {
                "sourceDigest": string(self.model["sourceSha"]),
                "generatedAt": string(self.model["generatedAt"]),
            },
        }
        extensions = self._market_extensions(description)
        if extensions:
            market["extensions"] = extensions
        market["plugins"] = [self._plugin(p) for p in records(self.model["plugins"])]
        return market

    def _market_extensions(self, description: str) -> JsonObject:
        name = string(self.model["name"])
        match self.harness:
            case Harness.CODEX:
                return {"codex": {"marketplace": {"interface": {"displayName": title(name)}}}}
            case Harness.CLAUDE:
                return {"claude": {"marketplace": {"description": description}}}
            case Harness.PI:
                package = pi_package(records(self.model["plugins"]), aggregate=True)
                return {"pi": {"package": package}}
            case Harness.GITHUB_COPILOT | Harness.AMP:
                return {}

    def _plugin(self, plugin: dict[str, object]) -> JsonObject:
        name = string(plugin["name"])
        components: list[Json] = []
        files: list[Json] = []
        self._references(plugin, components, files)
        result: JsonObject = {
            "name": name,
            "source": {"type": "COMPOSED"},
            "version": string(plugin["version"]),
            "description": string(plugin["description"]),
        }
        result |= self._attribution(plugin)
        result["components"] = components
        result["files"] = files
        extensions = self._plugin_extensions(plugin)
        if extensions:
            result["extensions"] = extensions
        return result

    def _attribution(self, plugin: dict[str, object]) -> JsonObject:
        """The author, license, and keywords, for a host whose manifest holds them."""
        owner = self.model["owner"]
        terms: JsonObject = {"license": LICENSE, "keywords": list[Json](keywords(plugin))}
        match self.harness:
            case Harness.CODEX:
                return {"author": {"name": string(record(owner)["name"])}, **terms}
            case Harness.CLAUDE | Harness.GITHUB_COPILOT:
                return {"author": json_value(owner), **terms}
            case Harness.AMP | Harness.PI:
                return {}

    def _references(
        self, plugin: dict[str, object], components: list[Json], files: list[Json]
    ) -> None:
        name = string(plugin["name"])

        for ref in records(plugin["references"]):
            kind, source = string(ref["type"]), string(ref["sourcePath"])
            match kind:
                case "SKILL":
                    skill = component(kind, string(ref["name"]), target(ref), source)
                    components.append(skill | skill_facts(self.sources, source).fields())
                case "INSTRUCTION":
                    components.append(component(kind, string(ref["name"]), target(ref), source))
                case "RESOURCE":
                    files.append({"path": target(ref), "source": source})
                case "AGENT":
                    self._agent(plugin, ref, components, files)
                case "HOOK":
                    pass  # `_hooks` adds these in the order of their paths.
                case _:
                    message = f"{name}: unknown reference kind {kind}"
                    raise ModelError(message)
        self._hooks(plugin, components, files)
        mcp = plugin.get("mcp")
        if mcp is not None and ships_mcp(self.harness):
            components.append(component("MCP", "mcp", ".mcp.json", string(mcp)))
        self._generated(plugin, files)
        if not components:
            raise ModelError(name)

    def _agent(
        self,
        plugin: dict[str, object],
        ref: dict[str, object],
        components: list[Json],
        files: list[Json],
    ) -> None:
        name = string(plugin["name"])
        agent = string(ref["name"])
        source = string(ref["sourcePath"])
        composed = {
            string(skill["name"]): skill_facts(self.sources, string(skill["sourcePath"])).invocation
            for skill in refs(plugin, "SKILL")
        }
        admit_preloads(name, agent, frontmatter(string(ref["text"])).skills, composed)
        match agent_form(self.harness, delegation(ref)):
            case ChildProfile(role):
                path = f"agents/{agent}.md"
                entry = self.policy(name, path, child_profile(ref, role, pi=False))
                components.append(agent_component(ref, path, string(entry["source"])))
            case PromptAndChildProfile(role):
                # A generic agent conversion drops inline assignments. Only the
                # current-session prompt needs Pi's argument placeholder.
                text = string(ref["text"])
                description = json.dumps(
                    frontmatter(text).fields["description"], ensure_ascii=False
                )
                prompt = f"---\ndescription: {description}\n---\n{body(text)}\n$ARGUMENTS\n"
                path = f"prompts/slopsentral-{agent}.md"
                entry = self.policy(name, path, prompt.encode())
                command = f"slopsentral-{agent}"
                components.append(component("COMMAND", command, path, string(entry["source"])))
                files.append({"path": target(ref), "source": source})
                files.append(
                    self.policy(name, f"subagents/{agent}.md", child_profile(ref, role, pi=True))
                )
            case Instructions():
                entry = self.policy(name, target(ref), body(string(ref["text"])).encode())
                self._agent_file(plugin, ref, string(entry["source"]), components, files)
            case WithoutRole():
                header, rest = split_agent(string(ref["text"]))
                cleaned = re.sub(r"(?m)^delegation\s*:[^\n]*\n?", "", header).rstrip()
                entry = self.policy(name, target(ref), (cleaned + "\n---\n" + rest).encode())
                self._agent_file(plugin, ref, string(entry["source"]), components, files)
            case Authored():
                self._agent_file(plugin, ref, source, components, files)

    def _agent_file(
        self,
        plugin: dict[str, object],
        ref: dict[str, object],
        source: str,
        components: list[Json],
        files: list[Json],
    ) -> None:
        """The agent at its own path, with the TOML file that Codex and Copilot also get."""
        components.append(agent_component(ref, target(ref), source))
        match self.harness:
            case Harness.CODEX | Harness.GITHUB_COPILOT:
                toml = "agents/" + basename(string(ref["sourcePath"])).removesuffix(".md") + ".toml"
                files.append(self.policy(string(plugin["name"]), toml, agent_toml(ref)))
            case Harness.AMP | Harness.PI | Harness.CLAUDE:
                pass

    def _hooks(
        self,
        plugin: dict[str, object],
        components: list[Json],
        files: list[Json],
    ) -> None:
        name = string(plugin["name"])
        registered = {target(ref) for ref in registered_hooks(self.harness, plugin)}
        for ref in sorted(refs(plugin, "HOOK"), key=target):
            files.extend(
                {"path": support, "source": "source/" + support}
                for support in strings(ref.get("supportFiles", []))
            )
            path = target(ref)
            data = encode(adapter(ref, root=roots_commands(self.harness)))
            entry = self.policy(name, path, data)
            if path in registered:
                hook = path.removeprefix("hooks/").removesuffix(".hooks.json")
                components.append(component("HOOKS", hook, path, string(entry["source"])))
            else:
                files.append(entry)
            files.append(
                self.policy(
                    name, "hooks/metadata/" + basename(string(ref["sourcePath"])), metadata(ref)
                )
            )
        if needs_hook_runtime(self.harness) and (
            refs(plugin, "HOOK") or refs(plugin, "INSTRUCTION")
        ):
            files.extend({"path": path, "source": source} for source, path in PI_RUNTIME)

    def _generated(self, plugin: dict[str, object], files: list[Json]) -> None:
        name = string(plugin["name"])
        match self.harness:
            case Harness.CODEX | Harness.GITHUB_COPILOT:
                if refs(plugin, "INSTRUCTION") or refs(plugin, "AGENT"):
                    files.append(self.policy(name, "AGENTS.md", agents_index(plugin)))
            case Harness.AMP:
                files.append(self.policy(name, "capabilities.json", encode(AMP_CAPABILITIES)))
                if refs(plugin, "INSTRUCTION"):
                    source, path = INSTRUCTION_LOADER
                    files.append({"path": path, "source": source})
                self._context(plugin, files)
            case Harness.PI:
                self._context(plugin, files)
            case Harness.CLAUDE:
                pass

    def _context(self, plugin: dict[str, object], files: list[Json]) -> None:
        """What a host that loads instructions in process reads in place of the hook command."""
        if user_instructions(plugin):
            context = encode({"userInstructions": True})
            path = "instructions/context.json"
            files.append(self.policy(string(plugin["name"]), path, context))

    def _plugin_extensions(self, plugin: dict[str, object]) -> JsonObject:
        owner = json_value(self.model["owner"])
        tags = list[Json](strings(plugin["tags"]))
        kind = category(strings(plugin["tags"]))
        match self.harness:
            case Harness.CODEX:
                return {
                    "codex": {
                        "entry": {
                            "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                            "category": kind,
                        },
                        "manifest": {"interface": self._interface(plugin)},
                    }
                }
            case Harness.CLAUDE:
                return {"claude": {"entry": {}}}
            case Harness.GITHUB_COPILOT:
                return {
                    "copilot": {
                        "entry": {
                            "description": string(plugin["description"]),
                            "version": string(plugin["version"]),
                            "author": owner,
                            "license": LICENSE,
                            "keywords": list[Json](keywords(plugin)),
                            "category": kind,
                            "tags": tags,
                            "strict": True,
                        },
                        "manifest": {"category": kind, "tags": tags},
                    }
                }
            case Harness.AMP:
                entrypoint: JsonObject = {"skillResultGuidance": AMP_GUIDANCE}
                if refs(plugin, "INSTRUCTION"):
                    entrypoint["instructionLoader"] = INSTRUCTION_LOADER[1]
                return {"amp": {"entrypoint": entrypoint}}
            case Harness.PI:
                extension: JsonObject = {"package": pi_package([plugin], aggregate=False)}
                if refs(plugin, "HOOK") or refs(plugin, "INSTRUCTION"):
                    extension["entrypoint"] = {"runtime": "hooks/pi-adapter.ts"}
                return {"pi": extension}

    def _interface(self, plugin: dict[str, object]) -> JsonObject:
        name, description = string(plugin["name"]), string(plugin["description"])
        kind = category(strings(plugin["tags"]))
        writes = bool(refs(plugin, "SKILL")) or bool(automatic(plugin))
        short = description if len(description) <= 72 else description[:69].rstrip() + "..."  # noqa: PLR2004
        result: JsonObject = {
            "displayName": title(name),
            "shortDescription": short,
            "longDescription": description,
            "developerName": string(record(self.model["owner"])["name"]),
            "category": kind,
            "capabilities": ["Interactive", "Write"] if writes else ["Interactive"],
        }
        for key, value in record(plugin["interface"]).items():
            if key not in INTERFACE_LINKS:
                message = f"{name}: unknown interface field {key}"
                raise ModelError(message)
            if value is not None:
                result[key] = string(value)
        result["brandColor"] = color(kind)
        result["defaultPrompt"] = [
            f"Use {title(name)} for this task.",
            f"Review this repo with {title(name)}.",
            f"Show the {title(name)} workflow.",
        ]
        return result


def emit(
    harness: Harness, model: object, sources: Mapping[str, bytes]
) -> tuple[JsonObject, dict[str, bytes]]:
    """Return the IR for one harness and the policy files it names, keyed by workspace path.

    `sources` holds the frozen source files by repository path; each skill's facts come from it.
    """
    emitter = Emitter(harness, record(model), sources)
    return emitter.ir(), emitter.generated


# Where Publish Harnesses puts the Claude bundles, each in the directory that xchg gives it.
BUNDLE_REPOSITORY = "https://github.com/amichne/slopsentral.git"
BUNDLE_BRANCH = "harness/claude"


def remote_marketplace(model: object) -> JsonObject:
    """Return the IR of the Claude marketplace whose plugins are on the branch of the bundles.

    A `REMOTE` source is in the format of its host, and xchg writes it unchanged. The document has
    no `provenance`: its tree is committed with its source, so a commit time would be stale there.
    """
    market = record(model)
    description = string(market["description"])
    return {
        "type": "XCHG_MARKETPLACE",
        "schemaVersion": 3,
        "origin": "claude",
        "name": string(market["name"]),
        "owner": json_value(market["owner"]),
        "description": description,
        "extensions": {"claude": {"marketplace": {"description": description}}},
        "plugins": [_remote_plugin(plugin) for plugin in records(market["plugins"])],
    }


def _remote_plugin(plugin: dict[str, object]) -> JsonObject:
    name = string(plugin["name"])
    spec: JsonObject = {
        "source": "git-subdir",
        "url": BUNDLE_REPOSITORY,
        "path": f"plugins/{name}",
        "ref": BUNDLE_BRANCH,
    }
    return {
        "name": name,
        "source": {"type": "REMOTE", "host": "claude", "spec": spec},
        "description": string(plugin["description"]),
    }
