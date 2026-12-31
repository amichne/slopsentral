from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import urllib.error
from contextlib import contextmanager
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import knowledge_ledger as ledger
import pytest

from tools import public_docs

if TYPE_CHECKING:
    from collections.abc import Generator

SCRIPT = Path(__file__).resolve().parents[1] / "public_docs.py"
HOME = "# Fixture\n\nRead the [guide](docs/guide.md#details).\n"
GUIDE = "# Guide\n\n## Details\n\nKeep the current source claim.\n\n```sh\nprintf 'literal <value>'\n```\n"
SITE = ledger.SourceRevision("https://example.test/owner/repo", "f" * 40)
STATEMENT = "Keep the current source claim."
LEDGER = (
    f'claim current-claim "{STATEMENT}"\n'
    "  in docs/guide.md#details\n"
    "  pins lines src/evidence.py#L1-L2\n"
    "  requires heading docs/guide.md#details\n"
)
CITING = "# Fixture\n\nRead the [guide](docs/guide.md#details).\n\n[The source holds](AGENTS.claims#current-claim).\n"


def write(root: Path, name: str, content: str) -> None:
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    _ = target.write_text(content, encoding="utf-8")


def fixture(root: Path, change: str = "") -> None:
    root.mkdir(parents=True)
    # The claim ledger reads the tree through Git.
    _ = subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    write(root, "README.md", HOME)
    write(root, "docs/guide.md", GUIDE)
    pages: list[dict[str, str]] = [
        {"source": "README.md", "route": "index", "description": "Read the project."},
        {"source": "docs/guide.md", "route": "guide", "description": "Use the guide."},
    ]
    routes = ["index", "guide"]
    redirects = [{"source": "/old", "destination": "/guide"}]
    page_changes = {
        "duplicate-route": ("route", "index"),
        "duplicate-source": ("source", "README.md"),
        "route-traversal": ("route", "../outside"),
        "source-output": ("source", "docs/public/guide.mdx"),
    }
    if change in page_changes:
        field, value = page_changes[change]
        pages[1][field] = value
    route_changes = {
        "nav-missing": ["index"],
        "nav-duplicate": ["index", "guide", "guide"],
        "nav-unmapped": ["index", "guide", "absent"],
    }
    if change in route_changes:
        routes = route_changes[change]
    if change == "redirect-missing":
        redirects[0]["destination"] = "/absent"
    mutate_source(root, change)
    write(
        root,
        "docs/site.json",
        json.dumps(
            {
                "schemaVersion": 1,
                "site": {
                    "name": "Fixture",
                    "theme": "mint",
                    "colors": {"primary": "#059669"},
                    "navigation": {"groups": [{"group": "Start", "pages": routes}]},
                    "redirects": redirects,
                },
                "pages": pages,
            }
        ),
    )


def label_guide(root: Path, label: object) -> None:
    """Give the fixture's guide page `label` as its sidebar title."""
    path = root / "docs/site.json"
    text = path.read_text(encoding="utf-8")
    described = '"description": "Use the guide."'
    assert text.count(described) == 1
    _ = path.write_text(
        text.replace(described, f'{described}, "sidebarTitle": {json.dumps(label)}'),
        encoding="utf-8",
    )


def test_sidebar_title_reaches_only_the_page_that_declares_it(tmp_path: Path) -> None:
    root = tmp_path / "project"
    fixture(root)
    label_guide(root, "Short label")
    result = cli(root, "sync")
    assert result.returncode == 0, result.stdout + result.stderr
    guide = (root / "docs/public/guide.mdx").read_text(encoding="utf-8")
    assert guide.startswith('---\ntitle: "Guide"\nsidebarTitle: "Short label"\ndescription: ')
    assert "sidebarTitle" not in (root / "docs/public/index.mdx").read_text(encoding="utf-8")


@pytest.mark.parametrize("label", ["", " ", "two\nlines", 1, None])
def test_sidebar_title_must_be_one_line_of_text(tmp_path: Path, label: object) -> None:
    root = tmp_path / "project"
    fixture(root)
    label_guide(root, label)
    result = cli(root, "sync")
    assert result.returncode != 0
    assert "sidebarTitle" in result.stdout + result.stderr
    assert not (root / "docs/public").exists()


def mutate_source(root: Path, change: str) -> None:
    replacements = {
        "source-output": ("docs/public/guide.mdx", GUIDE),
        "empty-source": ("docs/guide.md", ""),
        "missing-link": ("README.md", "# Fixture\n\nRead the [absent](docs/absent.md).\n"),
        "missing-anchor": ("README.md", "# Fixture\n\nRead the [guide](docs/guide.md#absent).\n"),
    }
    if change in replacements:
        name, text = replacements[change]
        write(root, name, text)
    if change == "missing-source":
        (root / "docs/guide.md").unlink()


def cli(root: Path, command: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), command, "--repo", str(root), *arguments],
        cwd=root.parent,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def report(result: subprocess.CompletedProcess[str]) -> dict[str, object]:
    value: dict[str, object] = json.loads(result.stdout)
    return value


def synced(root: Path) -> None:
    fixture(root)
    result = cli(root, "sync")
    assert result.returncode == 0, result.stdout + result.stderr
    assert report(result)["type"] == "SYNCED"


def files(root: Path) -> dict[Path, bytes]:
    return {
        path: path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.relative_to(root).parts
    }


def test_sync_preserves_code_rewrites_links_and_is_idempotent(tmp_path: Path) -> None:
    root = tmp_path / "project ; literal"
    fixture(root)
    write(root, "source/service.py", "def run(): return 1\n")
    write(
        root,
        "README.md",
        HOME + "\nRead the [source](source/service.py#L1).\n\n```md\n[Code](missing.md)\n```\n",
    )
    result = cli(root, "sync")
    assert result.returncode == 0, result.stdout + result.stderr
    assert report(result) == {"type": "SYNCED", "pages": 2, "removed": []}
    output = (root / "docs/public/index.mdx").read_text(encoding="utf-8")
    assert "[guide](/guide#details)" in output
    assert "{/* Generated by slopsentral-site." in output
    assert "<!--" not in output
    assert "https://github.com/amichne/slopsentral/blob/main/source/service.py#L1" in output
    assert "```md\n[Code](missing.md)\n```" in output
    assert "printf 'literal <value>'" in (root / "docs/public/guide.mdx").read_text(
        encoding="utf-8"
    )
    before = files(root)
    again = cli(root, "sync")
    assert again.returncode == 0, again.stdout + again.stderr
    assert files(root) == before


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("duplicate-route", "INPUT"),
        ("duplicate-source", "INPUT"),
        ("nav-missing", "INPUT"),
        ("nav-duplicate", "INPUT"),
        ("nav-unmapped", "INPUT"),
        ("redirect-missing", "INPUT"),
        ("route-traversal", "INPUT"),
        ("source-output", "INPUT"),
        ("missing-source", "MISSING_SOURCE"),
        ("empty-source", "SOURCE"),
        ("missing-link", "LINK"),
        ("missing-anchor", "LINK"),
    ],
)
def test_invalid_site_rejects_before_output(tmp_path: Path, change: str, code: str) -> None:
    root = tmp_path / "project"
    fixture(root, change)
    before = files(root)
    result = cli(root, "sync")
    assert result.returncode == 2, result.stdout + result.stderr
    assert report(result)["type"] == "REJECTED"
    assert report(result)["code"] == code
    assert files(root) == before


def test_a_route_whose_source_is_missing_names_the_route_and_path(tmp_path: Path) -> None:
    root = tmp_path / "project"
    fixture(root, "missing-source")
    result = cli(root, "sync")
    assert report(result) == {
        "type": "REJECTED",
        "code": "MISSING_SOURCE",
        "detail": "route guide maps absent docs/guide.md",
    }


def test_missing_site_manifest_rejects(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    result = cli(root, "sync")
    assert result.returncode == 2, result.stdout + result.stderr
    assert report(result)["type"] == "REJECTED"


@pytest.mark.parametrize("change", ["missing-tree", "missing-page", "edited-page", "extra-page"])
def test_sync_restores_the_projection_and_removes_unmapped_output(
    tmp_path: Path, change: str
) -> None:
    root = tmp_path / "project"
    synced(root)
    expected = files(root / "docs/public")
    match change:
        case "missing-tree":
            for path in (root / "docs/public").rglob("*"):
                if path.is_file():
                    path.unlink()
        case "missing-page":
            (root / "docs/public/guide.mdx").unlink()
        case "edited-page":
            write(root, "docs/public/guide.mdx", "# Guide\n\nUnreviewed copy.\n")
        case "extra-page":
            write(root, "docs/public/retired/extra.mdx", "# Unregistered\n")
        case _:
            raise AssertionError(change)
    result = cli(root, "sync")
    assert result.returncode == 0, result.stdout + result.stderr
    assert files(root / "docs/public") == expected
    assert not (root / "docs/public/retired").exists()


# Claims


def claim_fixture(root: Path, page: str = CITING) -> None:
    fixture(root)
    write(root, "AGENTS.md", "# Root\n\nRead the [guide](docs/guide.md).\n")
    write(root, "src/evidence.py", "def evidence():\n    return 1\n")
    write(root, "AGENTS.claims", LEDGER)
    write(root, "README.md", page)


def confirm(root: Path, identifier: str) -> None:
    assert ledger.main(["--repo", str(root), "confirm", identifier]) == 0


def rejection(root: Path) -> public_docs.Rejected:
    found = public_docs.prepare(root, SITE)
    assert isinstance(found, public_docs.Rejected)
    return found


def test_a_claim_reference_renders_a_citation_with_evidence_at_the_site_revision(
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    claim_fixture(root)
    confirm(root, "current-claim")
    projection = public_docs.prepare(root, SITE)
    assert not isinstance(projection, public_docs.Rejected)
    index = dict(projection.files)["index.mdx"].decode()
    revision = "f" * 40
    assert "[The source holds](#current-claim)." in index
    assert index.endswith(
        "## Cited claims\n\n"
        "### current-claim\n\n"
        f"{STATEMENT}\n\n"
        f"Evidence at `{revision}`:\n\n"
        f"- [Pins `lines src/evidence.py#L1-L2`]"
        f"(https://example.test/owner/repo/blob/{revision}/src/evidence.py#L1-L2)\n"
        f"- [Requires `heading docs/guide.md#details`]"
        f"(https://example.test/owner/repo/blob/{revision}/docs/guide.md#details)\n"
    )
    assert "AGENTS.claims" not in index


def test_the_cli_projects_evidence_links_on_main(tmp_path: Path) -> None:
    root = tmp_path / "project"
    claim_fixture(root)
    confirm(root, "current-claim")
    result = cli(root, "sync")
    assert result.returncode == 0, result.stdout + result.stderr
    index = (root / "docs/public/index.mdx").read_text(encoding="utf-8")
    assert "https://github.com/amichne/slopsentral/blob/main/src/evidence.py#L1-L2" in index


def test_a_statement_link_is_rewritten_relative_to_its_host(tmp_path: Path) -> None:
    root = tmp_path / "project"
    claim_fixture(root)
    statement = "Keep the [current](../README.md) source claim."
    write(root, "docs/guide.md", GUIDE.replace(STATEMENT, statement))
    write(root, "AGENTS.claims", LEDGER.replace(STATEMENT, statement))
    confirm(root, "current-claim")
    projection = public_docs.prepare(root, SITE)
    assert not isinstance(projection, public_docs.Rejected)
    assert (
        "Keep the [current](/index) source claim." in dict(projection.files)["index.mdx"].decode()
    )


def test_an_unreviewed_citation_is_refused_by_name(tmp_path: Path) -> None:
    root = tmp_path / "project"
    claim_fixture(root)
    confirm(root, "current-claim")
    write(root, "README.md", CITING.replace("The source holds", "The source still holds"))
    found = rejection(root)
    assert found == public_docs.Rejected(
        public_docs.Code.CITATION_STALE,
        "README.md:5 cites current-claim: README.md#fixture PASSAGE_CHANGED",
    )


def test_a_changed_paraphrase_in_the_host_section_is_refused_by_name(tmp_path: Path) -> None:
    root = tmp_path / "project"
    claim_fixture(root, HOME)
    paraphrase = "[The source holds](../AGENTS.claims#current-claim)."
    write(root, "docs/guide.md", GUIDE.replace(STATEMENT, paraphrase))
    confirm(root, "current-claim")
    projection = public_docs.prepare(root, SITE)
    assert not isinstance(projection, public_docs.Rejected)
    assert "[The source holds](#current-claim)." in dict(projection.files)["guide.mdx"].decode()
    write(root, "docs/guide.md", GUIDE.replace(STATEMENT, paraphrase.replace("holds", "keeps")))
    found = rejection(root)
    assert found.code is public_docs.Code.CITATION_STALE
    assert found.detail.endswith("docs/guide.md#details PASSAGE_CHANGED")


def test_a_citation_of_a_stale_claim_is_refused_by_name(tmp_path: Path) -> None:
    root = tmp_path / "project"
    claim_fixture(root)
    confirm(root, "current-claim")
    write(root, "src/evidence.py", "def evidence():\n    return 2\n")
    found = rejection(root)
    assert found == public_docs.Rejected(
        public_docs.Code.CLAIM_NOT_VALID, "README.md:5 cites current-claim, which is STALE"
    )


def test_a_page_hosting_an_invalid_claim_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "project"
    claim_fixture(root, HOME)
    write(root, "src/evidence.py", "def evidence():\n    return 1\n")
    found = rejection(root)
    assert found == public_docs.Rejected(
        public_docs.Code.CLAIM_NOT_VALID, "docs/guide.md hosts current-claim, which is STALE"
    )


def test_ledger_input_errors_stop_the_projection(tmp_path: Path) -> None:
    root = tmp_path / "project"
    claim_fixture(root, CITING.replace("#current-claim", "#absent-claim"))
    assert rejection(root).code is public_docs.Code.LEDGER


def test_a_heading_that_collides_with_a_citation_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "project"
    claim_fixture(root, CITING + "\n## Current claim\n\nText.\n")
    confirm(root, "current-claim")
    assert rejection(root).code is public_docs.Code.INPUT


def test_a_page_without_citations_gets_no_citation_section(tmp_path: Path) -> None:
    root = tmp_path / "project"
    claim_fixture(root, HOME)
    confirm(root, "current-claim")
    projection = public_docs.prepare(root, SITE)
    assert not isinstance(projection, public_docs.Rejected)
    assert all(b"Cited claims" not in content for _, content in projection.files)


@contextmanager
def site_server(
    responses: dict[str, tuple[int, str, str]],
) -> Generator[tuple[str, list[str]]]:
    requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            requests.append(path)
            status, content_type, body = responses.get(
                path, (HTTPStatus.NOT_FOUND, "text/plain", "Missing page")
            )
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.end_headers()
            _ = self.wfile.write(
                body.replace("{{ORIGIN}}", f"http://127.0.0.1:{server.server_port}").encode("utf-8")
            )

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            worker.join()


def live_responses() -> dict[str, tuple[int, str, str]]:
    return {
        "/index.md": (
            HTTPStatus.OK,
            "text/markdown; charset=utf-8",
            "> ## Documentation Index\n\n# Fixture\n\nRead the [guide]({{ORIGIN}}/guide.md#details).\n",
        ),
        "/guide.md": (
            HTTPStatus.OK,
            "text/markdown; charset=utf-8",
            GUIDE.replace("```sh", "```sh theme={null}"),
        ),
    }


def test_live_reads_all_routes_and_matches_rendered_markdown(tmp_path: Path) -> None:
    root = tmp_path / "project"
    synced(root)
    with site_server(live_responses()) as (url, requests):
        result = cli(root, "live", "--base-url", url, "--timeout", "0")
    assert result.returncode == 0, result.stdout + result.stderr
    assert report(result)["type"] == "LIVE"
    assert set(requests) == {"/index.md", "/guide.md"}


@pytest.mark.parametrize("change", ["stale-body", "appended-stale", "html-login", "missing-page"])
def test_live_rejects_stale_body_login_and_missing_page(tmp_path: Path, change: str) -> None:
    root = tmp_path / "project"
    synced(root)
    responses = live_responses()
    match change:
        case "stale-body":
            responses["/guide.md"] = (
                HTTPStatus.OK,
                "text/markdown",
                "# Guide\n\n## Details\n\nKeep the old source claim.\n",
            )
        case "appended-stale":
            responses["/guide.md"] = (
                HTTPStatus.OK,
                "text/markdown",
                GUIDE + "\nOld contradictory instructions.\n",
            )
        case "html-login":
            responses["/guide.md"] = (
                HTTPStatus.OK,
                "text/html",
                "<html><body>Sign in to continue</body></html>",
            )
        case "missing-page":
            del responses["/guide.md"]
        case _:
            raise AssertionError(change)
    with site_server(responses) as (url, _requests):
        result = cli(root, "live", "--base-url", url, "--timeout", "0")
    assert result.returncode != 0, result.stdout + result.stderr
    assert report(result)["type"] != "LIVE"


def test_link_titles_references_and_multiline_code_spans(tmp_path: Path) -> None:
    root = tmp_path / "project"
    fixture(root)
    literal = "``[literal](docs/guide.md) ` tick``"
    multiline = "`literal\n[link](docs/guide.md)`"
    write(
        root,
        "README.md",
        HOME
        + '\n[angle](<docs/guide.md#details> "Keep title")\n[reference][g]\n\n'
        + '[g]: docs/guide.md#details "Reference title"\n\n'
        + literal
        + "\n\n"
        + multiline
        + "\n",
    )
    result = cli(root, "sync")
    assert result.returncode == 0, result.stdout + result.stderr
    output = (root / "docs/public/index.mdx").read_text(encoding="utf-8")
    assert '[angle](/guide#details "Keep title")' in output
    assert '[g]: /guide#details "Reference title"' in output
    assert literal in output
    assert multiline in output


@pytest.mark.parametrize("target", ["public-root", "page"])
def test_output_symlinks_reject_without_foreign_writes(tmp_path: Path, target: str) -> None:
    root = tmp_path / "project"
    fixture(root)
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    sentinel = foreign / "sentinel.txt"
    _ = sentinel.write_text("Keep foreign bytes.\n", encoding="utf-8")
    output = root / "docs/public"
    if target == "public-root":
        output.symlink_to(foreign, target_is_directory=True)
    else:
        output.mkdir()
        (output / "guide.mdx").symlink_to(sentinel)
    before = files(foreign)
    result = cli(root, "sync")
    assert result.returncode == 2, result.stdout + result.stderr
    assert report(result)["type"] == "REJECTED"
    assert files(foreign) == before


def test_site_assets_are_copied_from_their_source_and_missing_ones_rejected(
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    fixture(root)
    manifest = root / "docs/site.json"
    _ = manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            '"theme": "mint"', '"theme": "mint", "logo": {"light": "/images/logo.svg"}'
        ),
        encoding="utf-8",
    )
    logo = '<svg xmlns="http://www.w3.org/2000/svg"/>'
    write(root, "docs/site/images/logo.svg", logo)
    accepted = cli(root, "sync")
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert (root / "docs/public/images/logo.svg").read_text(encoding="utf-8") == logo
    (root / "docs/site/images/logo.svg").unlink()
    rejected = cli(root, "sync")
    assert rejected.returncode == 2, rejected.stdout + rejected.stderr
    assert report(rejected)["code"] == "MISSING_SOURCE"


def test_negative_live_timeout_rejects_before_network(tmp_path: Path) -> None:
    root = tmp_path / "project"
    synced(root)
    with site_server(live_responses()) as (url, requests):
        result = cli(root, "live", "--base-url", url, "--timeout", "-1")
    assert result.returncode == 2, result.stdout + result.stderr
    assert report(result)["type"] == "REJECTED"
    assert requests == []


def test_live_rejects_changed_link_destination_with_same_label(tmp_path: Path) -> None:
    root = tmp_path / "project"
    synced(root)
    responses = live_responses()
    responses["/index.md"] = (
        HTTPStatus.OK,
        "text/markdown",
        "# Fixture\n\nRead the [guide](https://obsolete.invalid/removed#wrong).\n",
    )
    with site_server(responses) as (url, _requests):
        result = cli(root, "live", "--base-url", url, "--timeout", "0")
    assert result.returncode == 1, result.stdout + result.stderr
    assert report(result)["type"] == "STALE"


def test_live_rejects_code_moved_into_conditional(tmp_path: Path) -> None:
    root = tmp_path / "project"
    fixture(root)
    source = GUIDE + "\n```python\nif ready:\n    prepare()\narchive()\n```\n"
    write(root, "docs/guide.md", source)
    accepted = cli(root, "sync")
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    responses = live_responses()
    responses["/guide.md"] = (
        HTTPStatus.OK,
        "text/markdown",
        source.replace("\narchive()\n", "\n    archive()\n"),
    )
    with site_server(responses) as (url, _requests):
        result = cli(root, "live", "--base-url", url, "--timeout", "0")
    assert result.returncode == 1, result.stdout + result.stderr
    assert report(result)["type"] == "STALE"


def test_live_rejects_appended_visible_html(tmp_path: Path) -> None:
    root = tmp_path / "project"
    synced(root)
    responses = live_responses()
    responses["/guide.md"] = (
        HTTPStatus.OK,
        "text/markdown",
        GUIDE + "\n<div>Obsolete instructions.</div>\n",
    )
    with site_server(responses) as (url, _requests):
        result = cli(root, "live", "--base-url", url, "--timeout", "0")
    assert result.returncode == 1, result.stdout + result.stderr
    assert report(result)["type"] == "STALE"


@pytest.mark.parametrize("change", ["query", "fragment", "external"])
def test_live_preserves_query_fragment_and_external_target(tmp_path: Path, change: str) -> None:
    root = tmp_path / "project"
    fixture(root)
    source = (
        "# Fixture\n\nRead the [guide](docs/guide.md?mode=read#details).\n\n"
        "Read the [reference](https://authority.example/item?version=2#contract).\n"
    )
    write(root, "README.md", source)
    synced_result = cli(root, "sync")
    assert synced_result.returncode == 0, synced_result.stdout + synced_result.stderr
    remote = source.replace(
        "docs/guide.md?mode=read#details", "{{ORIGIN}}/guide.md?mode=read#details"
    )
    responses = live_responses()
    responses["/index.md"] = (HTTPStatus.OK, "text/markdown", remote)
    with site_server(responses) as (url, _requests):
        accepted = cli(root, "live", "--base-url", url, "--timeout", "0")
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    replacements = {
        "query": ("mode=read", "mode=delete"),
        "fragment": ("#details", "#wrong"),
        "external": ("authority.example/item", "obsolete.invalid/removed"),
    }
    before, after = replacements[change]
    responses["/index.md"] = (HTTPStatus.OK, "text/markdown", remote.replace(before, after))
    with site_server(responses) as (url, _requests):
        rejected = cli(root, "live", "--base-url", url, "--timeout", "0")
    assert rejected.returncode == 1, rejected.stdout + rejected.stderr
    assert report(rejected)["type"] == "STALE"


@pytest.mark.parametrize("homepage", ["", "/", "/index", "/index.md"])
def test_live_accepts_only_native_homepage_aliases(tmp_path: Path, homepage: str) -> None:
    root = tmp_path / "project"
    fixture(root)
    responses = live_responses()
    responses["/index.md"] = (
        HTTPStatus.OK,
        "text/markdown",
        HOME.replace("docs/guide.md", "{{ORIGIN}}/guide.md")
        + "\nRead the [homepage]({{ORIGIN}}/index.md?mode=read#intro).\n",
    )
    with site_server(responses) as (url, _requests):
        write(
            root, "README.md", HOME + f"\nRead the [homepage]({url}{homepage}?mode=read#intro).\n"
        )
        synced_result = cli(root, "sync")
        assert synced_result.returncode == 0, synced_result.stdout + synced_result.stderr
        result = cli(root, "live", "--base-url", url, "--timeout", "0")
    assert result.returncode == 0, result.stdout + result.stderr
    assert report(result)["type"] == "LIVE"


@pytest.mark.parametrize("change", ["path", "query", "fragment", "external"])
def test_native_homepage_equivalence_keeps_destination_semantics(
    tmp_path: Path, change: str
) -> None:
    root = tmp_path / "project"
    fixture(root)
    replacements = {
        "path": ("/index.md?", "/index.mdx?"),
        "query": ("mode=read", "mode=delete"),
        "fragment": ("#intro", "#obsolete"),
        "external": ("{{ORIGIN}}/index.md?", "https://obsolete.invalid/index.md?"),
    }
    target = "{{ORIGIN}}/index.md?mode=read#intro"
    before, after = replacements[change]
    responses = live_responses()
    responses["/index.md"] = (
        HTTPStatus.OK,
        "text/markdown",
        HOME.replace("docs/guide.md", "{{ORIGIN}}/guide.md")
        + f"\nRead the [homepage]({target.replace(before, after)}).\n",
    )
    with site_server(responses) as (url, _requests):
        write(root, "README.md", HOME + f"\nRead the [homepage]({url}?mode=read#intro).\n")
        synced_result = cli(root, "sync")
        assert synced_result.returncode == 0, synced_result.stdout + synced_result.stderr
        result = cli(root, "live", "--base-url", url, "--timeout", "0")
    assert result.returncode == 1, result.stdout + result.stderr
    assert report(result)["type"] == "STALE"


TABLE = "\n| Action | Outcome |\n| --- | --- |\n| keep | accepted |\n"


def test_live_accepts_native_table_separator_width(tmp_path: Path) -> None:
    root = tmp_path / "project"
    fixture(root)
    write(root, "docs/guide.md", GUIDE + TABLE)
    synced_result = cli(root, "sync")
    assert synced_result.returncode == 0, synced_result.stdout + synced_result.stderr
    responses = live_responses()
    responses["/guide.md"] = (
        HTTPStatus.OK,
        "text/markdown",
        GUIDE + TABLE.replace("| --- | --- |", "| - | - |"),
    )
    with site_server(responses) as (url, _requests):
        result = cli(root, "live", "--base-url", url, "--timeout", "0")
    assert result.returncode == 0, result.stdout + result.stderr
    assert report(result)["type"] == "LIVE"


@pytest.mark.parametrize("change", ["content", "columns", "structure"])
def test_native_table_equivalence_preserves_cells_and_structure(
    tmp_path: Path, change: str
) -> None:
    root = tmp_path / "project"
    fixture(root)
    write(root, "docs/guide.md", GUIDE + TABLE)
    synced_result = cli(root, "sync")
    assert synced_result.returncode == 0, synced_result.stdout + synced_result.stderr
    tables = {
        "content": "\n| Action | Outcome |\n| - | - |\n| keep | rejected |\n",
        "columns": "\n| Outcome | Action |\n| - | - |\n| accepted | keep |\n",
        # The flattened text order matches the original two-column table.
        "structure": "\n| Action |\n| - |\n| Outcome |\n| keep |\n| accepted |\n",
    }
    responses = live_responses()
    responses["/guide.md"] = (HTTPStatus.OK, "text/markdown", GUIDE + tables[change])
    with site_server(responses) as (url, _requests):
        result = cli(root, "live", "--base-url", url, "--timeout", "0")
    assert result.returncode == 1, result.stdout + result.stderr
    assert report(result)["type"] == "STALE"


def test_live_timeout_keeps_last_actual_response_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "project"
    fixture(root)
    projection = public_docs.prepare(root)
    origin = public_docs.admit_origin("https://docs.example.test")
    assert not isinstance(projection, public_docs.Rejected)
    assert not isinstance(origin, public_docs.Rejected)
    stale_body = "# Earlier deployment\n\nKeep the old explanation.\n"
    fetch_calls: list[float] = []
    clock = [0.0]

    def monotonic() -> float:
        return clock[0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    def fetch(_origin: object, _page: object, timeout: float) -> str:
        fetch_calls.append(timeout)
        return stale_body

    monkeypatch.setattr(public_docs.time, "monotonic", monotonic)
    monkeypatch.setattr(public_docs.time, "sleep", sleep)
    monkeypatch.setattr(public_docs, "fetch", fetch)
    result = public_docs.live(projection, origin, timeout=5)
    assert result["type"] == "STALE"
    assert len(fetch_calls) == 2
    assert clock == [5.0]
    pages = result["pages"]
    assert public_docs.sequence(pages)
    expected_digest = hashlib.sha256(stale_body.encode()).hexdigest()
    for page in pages:
        assert public_docs.mapping(page)
        assert page["outcome"] == "CONTENT_MISMATCH"
        assert page["responseSha256"] == expected_digest


@pytest.mark.parametrize(
    ("status", "content_type", "detail"),
    [
        (HTTPStatus.FORBIDDEN, "text/plain", "http-status:403"),
        (HTTPStatus.OK, "text/html; private=secret-token", "content-type:text/html"),
    ],
)
def test_live_fetch_failure_keeps_bounded_diagnosis(
    tmp_path: Path, status: int, content_type: str, detail: str
) -> None:
    root = tmp_path / "project"
    synced(root)
    responses = live_responses()
    responses["/guide.md"] = (status, content_type, "private payload secret-token")
    with site_server(responses) as (url, _requests):
        result = cli(root, "live", "--base-url", url, "--timeout", "0")
    assert result.returncode == 1, result.stdout + result.stderr
    assert detail in result.stdout
    assert "private payload" not in result.stdout
    assert "secret-token" not in result.stdout


def test_deadline_does_not_become_http_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "project"
    fixture(root)
    projection = public_docs.prepare(root)
    origin = public_docs.admit_origin("https://docs.example.test")
    assert not isinstance(projection, public_docs.Rejected)
    assert not isinstance(origin, public_docs.Rejected)

    def fetch(_origin: object, _page: object, _timeout: float) -> str:
        pytest.fail("expired attempt invoked transport")

    monkeypatch.setattr(public_docs.time, "monotonic", lambda: 10.0)
    monkeypatch.setattr(public_docs, "fetch", fetch)
    result = public_docs.live_page(origin, projection.pages[0], deadline=5)
    assert result["outcome"] == "NOT_FETCHED"
    assert result["reason"] == "DEADLINE"
    assert "failure" not in result


def test_transport_failure_reports_class_without_exception_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "project"
    fixture(root)
    projection = public_docs.prepare(root)
    origin = public_docs.admit_origin("https://docs.example.test")
    assert not isinstance(projection, public_docs.Rejected)
    assert not isinstance(origin, public_docs.Rejected)

    def unavailable(_request: object, *, timeout: float) -> None:
        assert timeout > 0
        raise urllib.error.URLError(TimeoutError("private credential secret-token"))

    monkeypatch.setattr(public_docs.urllib.request, "urlopen", unavailable)
    result = public_docs.fetch(origin, projection.pages[0], timeout=1)
    assert isinstance(result, public_docs.Rejected)
    assert result.code == public_docs.Code.FETCH
    assert result.detail == "transport:TimeoutError"
    assert "secret-token" not in result.detail


def test_response_admission_rejects_cross_origin_and_size_without_url_payload() -> None:
    origin = public_docs.admit_origin("https://docs.example.test")
    assert not isinstance(origin, public_docs.Rejected)
    redirected = public_docs.response_failure(
        origin, "text/markdown", "https://foreign.invalid/private?token=secret-token", 1
    )
    assert isinstance(redirected, public_docs.Rejected)
    assert redirected.detail == "cross-origin-response"
    assert "secret-token" not in redirected.detail
    oversized = public_docs.response_failure(
        origin, "text/markdown", "https://docs.example.test/guide.md", 2_000_001
    )
    assert isinstance(oversized, public_docs.Rejected)
    assert oversized.detail == "response-size-limit:2000000"


def test_live_receipt_keeps_expected_data_and_checker_commits_separate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin = public_docs.admit_origin("https://docs.example.test")
    assert not isinstance(origin, public_docs.Rejected)
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    monkeypatch.setenv("SLOPSENTRAL_SITE_EXPECTED_COMMIT", "b" * 40)
    result = public_docs.live_receipt(origin, [], "STALE")
    assert result["expectedCommit"] == "b" * 40
    assert result["checkerCommit"] == "a" * 40


def test_live_needs_one_complete_fresh_attempt_for_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "project"
    fixture(root)
    projection = public_docs.prepare(root)
    origin = public_docs.admit_origin("https://docs.example.test")
    assert not isinstance(projection, public_docs.Rejected)
    assert not isinstance(origin, public_docs.Rejected)
    routes = {id(page): page.route for page in projection.pages}
    calls = {"index": 0, "guide": 0}
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    def inspect(_origin: object, page: object, _deadline: float) -> dict[str, object]:
        route = routes[id(page)]
        calls[route] += 1
        if calls[route] == 1:
            return {
                "route": route,
                "outcome": "MATCH" if route == "index" else "CONTENT_MISMATCH",
                "responseSha256": "a" * 64,
            }
        clock[0] = 45.0
        return (
            {"route": route, "outcome": "NOT_FETCHED", "reason": "DEADLINE"}
            if route == "index"
            else {"route": route, "outcome": "MATCH", "responseSha256": "b" * 64}
        )

    monkeypatch.setattr(public_docs.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(public_docs.time, "sleep", sleep)
    monkeypatch.setattr(public_docs, "live_page", inspect)
    result = public_docs.live(projection, origin, timeout=45)
    assert calls == {"index": 2, "guide": 2}
    assert result["type"] == "STALE"
    pages = result["pages"]
    assert public_docs.sequence(pages)
    index = pages[0]
    assert public_docs.mapping(index)
    assert index["outcome"] == "MATCH"
    assert index["responseSha256"] == "a" * 64
    assert index["lastAttempt"] == {"outcome": "NOT_FETCHED", "reason": "DEADLINE"}
