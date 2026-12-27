from pathlib import Path

from build_tree import Obstacle, ObstacleKind, Search, search

ROUTE = ("build", "test-results")


def add(root: Path, name: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return path


def test_ordinary_links_are_harmless(tmp_path: Path) -> None:
    root, outside = tmp_path / "root", tmp_path / "outside"
    outside.mkdir()
    report = add(root, "app/build/test-results/test/TEST-A.xml")
    _ = add(root, "app/src/main.txt")
    for directory in ("node_modules", ".gradle", "app/build/framework"):
        (root / directory).mkdir()
    (root / "alias").symlink_to(root / "app")
    (root / "loop").symlink_to(root)
    (root / "app/build/framework/Current").symlink_to(root / "app/src")
    (root / "node_modules/package").symlink_to(outside)
    (root / ".gradle/cache").symlink_to(outside)
    (root / "broken").symlink_to(tmp_path / "absent")
    assert search(root, None, ROUTE) == Search((report,), ())


def test_links_that_can_hide_reports(tmp_path: Path) -> None:
    root, outside = tmp_path / "root", tmp_path / "outside"
    _ = add(root, "out/app/test-results/test/TEST-A.xml")
    (root / "app").mkdir()
    (root / "core/build").mkdir(parents=True)
    outside.mkdir()
    links = {
        root / "app/build": root / "out/app",
        root / "core/build/test-results": root / "out/app/test-results",
        root / "elsewhere": outside,
        root / "ring": root / "ring",
    }
    for link, target in links.items():
        link.symlink_to(target)
    found = search(root, None, ROUTE)
    assert found.files == ()
    assert found.obstacles == tuple(
        Obstacle(
            ObstacleKind.UNREADABLE if link.name == "ring" else ObstacleKind.LINKED,
            link,
        )
        for link in sorted(links)
    )


def test_module_search(tmp_path: Path) -> None:
    report = add(tmp_path, "a/b/build/test-results/test/TEST-A.xml")
    (tmp_path / "linked").symlink_to(tmp_path / "a")
    assert search(tmp_path, ":a:b", ROUTE) == Search((report,), ())
    for absent in (":a", ":", "a:b", ":a:..:a:b"):
        assert search(tmp_path, absent, ROUTE) == Search((), ())
    linked = Obstacle(ObstacleKind.LINKED, tmp_path / "linked/b/build")
    assert search(tmp_path, ":linked:b", ROUTE) == Search((), (linked,))
