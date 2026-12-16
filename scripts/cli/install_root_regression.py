#!/usr/bin/env python3
"""`--root PATH` chooses where programs are installed, listed and removed."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PROGRAM = ROOT / "build/elisapkg"


class User:
    """A user with one project, whose programs normally go elsewhere."""

    def __init__(self, work: Path) -> None:
        self.work, self.usual = work, work / "usual"
        self.environment = {**os.environ, "HOME": str(work), "ELISAPKG_HOME": str(work / "home"), "ELISAPKG_INSTALL_PREFIX": str(self.usual)}
        self.run("make a project", 0, "", "new", "app")
        self.project = work / "app"

    def run(self, description: str, status: int, text: str, *arguments: object, folder: Path | None = None) -> None:
        result = subprocess.run([str(PROGRAM), *map(str, arguments)], cwd=folder or self.work, env=self.environment, text=True, capture_output=True, timeout=300, check=False)
        output = result.stdout + result.stderr
        assert result.returncode == status and text in output, f"{description}: exit {result.returncode}: {output}"


def check_round_trip(user: User) -> None:
    """Every way to write one folder finds the program installed there."""
    tools = user.work / "some/tools"
    user.run("install", 0, f"installed app to {tools}/bin/app", "install", "--path", "app", "--root", "some/tools")
    assert (tools / "bin/app").is_file() and (tools / "share/elisapkg/receipts/app").is_file()
    assert not user.usual.exists() and not (user.project / "some").exists(), "the program went elsewhere"
    assert "Hello" in subprocess.run([str(tools / "bin/app")], text=True, capture_output=True, timeout=60, check=True).stdout
    (user.work / "link").symlink_to(user.work / "some", target_is_directory=True)
    for root in (tools, f"{tools}/", "some//./tools", "app/../some/tools", "link/tools"):
        user.run(f"list {root}", 0, f"app 0.1.0  {tools}/bin/app", "install", "--list", "--root", root)
    user.run("from inside the project", 0, f"app 0.1.0  {tools}/bin/app", "install", "--list", "--root=../../some/tools", folder=user.project / "src")
    user.run("the usual folder is empty", 0, f"no programs are installed in {user.usual}/bin", "install", "--list")
    user.run("not in the usual folder", 7, f"no installed program is named `app` in {user.usual}/bin", "uninstall", "app")
    user.run("install again from inside the project", 0, f"replaced app at {tools}/bin/app", "install", "--local", "--root", "../../some/tools", folder=user.project / "src")
    user.run("remove", 0, "uninstalled app", "uninstall", "--root", "../../some/tools", "app", folder=user.project / "src")
    assert not (tools / "bin/app").exists()
    user.run("nothing is left", 7, f"no installed program is named `app` in {tools}/bin", "uninstall", "app", "--root", tools)


def check_refusals(user: User) -> None:
    for arguments in (["install", "--local", "--root"], ["install", "--list", "--root", ""], ["uninstall", "app", "--root", "--local"], ["install", "--root="]):
        user.run(f"no value: {arguments}", 2, "`--root` needs a value", *arguments, folder=user.project)
    user.run("twice", 2, "`--root` may be given only once", "install", "--local", "--root", "a", "--root", "b", folder=user.project)
    user.run("a missing folder's parent", 2, "`--root` names no folder", "install", "--local", "--root", "missing/../tools", folder=user.project)
    user.run("another command", 2, "unexpected argument `--root`", "build", "--root", "a", folder=user.project)
    user.run("a package name", 5, "", "install", "somepackage", "--root", "a", folder=user.project)
    user.run("list with more", 2, "takes no other argument than `--root PATH`", "install", "--list", "--root", "a", "--local")
    user.run("pip's name for it", 2, "`elisapkg install --root PATH`", "install", "--local", "--prefix", "a", folder=user.project)
    user.run("a file", 7, "", "install", "--local", "--root", "elisapkg.json", folder=user.project)
    shared = user.work / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    user.run("a folder others can write to", 7, 'shared\n  belongs to another user or can be changed by one', "install", "--local", "--root", shared, folder=user.project)
    assert not list(shared.iterdir())
    assert sorted(path.name for path in user.project.iterdir() if not path.name.startswith(".")) == ["elisapkg.json", "elisapkg.lock", "src"], list(user.project.iterdir())


def main() -> None:
    # A folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="elisapkg-root-", dir=ROOT / "build") as temporary:
        user = User(Path(temporary).resolve())
        check_round_trip(user)
        check_refusals(user)
    print("install root regression passed")


if __name__ == "__main__":
    main()
