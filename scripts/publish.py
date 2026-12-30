"""Puts single posts on the live site, or takes them off, by pushing to GitHub.

Each change is built in a temporary clean copy of what is already live, so
other drafts and unfinished design edits on this computer never go out with it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

REPO_URL = "git@github.com:ratancode/ratan.dev.git"
BRANCH = "main"
POSTS = "content/posts"
LIVE = f"refs/remotes/origin/{BRANCH}"  # The last known state of GitHub.


class PublishError(Exception):
    pass


def git(folder: Path, *args: str, env: dict[str, str] | None = None) -> bytes:
    settings = {
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=10",
        "LC_ALL": "C",
    }
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=folder,
            env=os.environ | settings | (env or {}),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        raise PublishError("GitHub took too long to answer. Check your connection and try again.") from None
    if result.returncode:
        raise PublishError(explain(result.stderr.decode(errors="replace").strip()))
    return result.stdout


def git_text(folder: Path, *args: str) -> str:
    return git(folder, *args).decode().strip()


def explain(error: str) -> str:
    if "Permission denied (publickey)" in error:
        return "GitHub refused your SSH key. It may have a passphrase, or may have been removed from your account."
    if "Could not resolve host" in error or "timed out" in error or "unreachable" in error:
        return "Could not reach GitHub. Check your internet connection."
    if "[rejected]" in error:
        return "GitHub changed while publishing. Try again."
    return f"Git reported a problem: {error}"


def refresh(root: Path) -> None:
    git(root, "fetch", "--quiet", REPO_URL, f"+{BRANCH}:{LIVE}")


def live_file(root: Path, path: str) -> bytes | None:
    try:
        return git(root, "show", f"{LIVE}:{path}")
    except PublishError:
        return None


def live_posts(root: Path) -> list[str]:
    try:
        names = git(root, "ls-tree", "--name-only", "-z", LIVE, POSTS + "/").decode().split("\0")
    except PublishError:
        return []
    return [Path(name).name for name in names if name.endswith(".md")]


def is_same(root: Path, path: Path) -> bool:
    """Whether a file here is the same as the one on GitHub."""
    return path.is_file() and live_file(root, path.relative_to(root).as_posix()) == path.read_bytes()


def remove_post(copy: Path, slug: str, slug_of: Callable[[str], str]) -> bool:
    old = [path for path in (copy / POSTS).glob("*.md") if slug_of(path.name) == slug]
    for path in old:
        path.unlink()
    (copy / "post" / f"{slug}.html").unlink(missing_ok=True)
    return bool(old)


def publish(root: Path, source: Path, title: str, images: list[Path], slug_of: Callable[[str], str]) -> bool:
    """Makes one post live as it is now. Returns False if it already was."""

    def change(copy: Path) -> str:
        verb = "Update" if remove_post(copy, slug_of(source.name), slug_of) else "Publish"
        for path in (source, *images):
            target = copy / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        return f'{verb} "{title}"'

    return push_change(root, change)


def unpublish(root: Path, slug: str, title: str, slug_of: Callable[[str], str]) -> bool:
    """Takes one post off the site. Returns False if it was not there."""

    def change(copy: Path) -> str:
        remove_post(copy, slug, slug_of)
        return f'Unpublish "{title}"'

    return push_change(root, change)


def push_change(root: Path, change: Callable[[Path], str]) -> bool:
    if git_text(root, "rev-parse", "--abbrev-ref", "HEAD") != BRANCH:
        raise PublishError(f"Switch back to the {BRANCH} branch first.")
    refresh(root)
    head = git_text(root, "rev-parse", "HEAD")
    if head != git_text(root, "rev-parse", LIVE):
        raise PublishError("This computer and GitHub have different commits. Push or pull those first.")

    with tempfile.TemporaryDirectory(prefix="ratan-dev-") as folder:
        copy = Path(folder) / "site"
        git(root, "clone", "--quiet", "--branch", BRANCH, str(root), str(copy))
        message = change(copy)
        build = subprocess.run(
            [sys.executable, "-B", str(copy / "scripts" / "generate-site.py"), "--prune-images"],
            capture_output=True,
            text=True,
        )
        if build.returncode:
            raise PublishError(f"Could not build the site: {build.stderr.strip().splitlines()[-1]}")

        git(copy, "add", "--all")
        if not git(copy, "status", "--porcelain"):
            return False
        name, email = git_text(copy, "log", "-1", "--format=%an%n%ae").splitlines()
        git(copy, "-c", f"user.name={name}", "-c", f"user.email={email}", "commit", "--quiet", "-m", message)
        git(copy, "push", "--quiet", REPO_URL, f"HEAD:{BRANCH}")
        git(root, "fetch", "--quiet", str(copy), "HEAD")

    # Record the new commit here too, without touching any files or other staged changes.
    commit = git_text(root, "rev-parse", "FETCH_HEAD")
    changed = git(root, "diff", "--name-only", "--no-renames", "-z", head, commit).decode().rstrip("\0").split("\0")
    git(root, "update-ref", f"refs/heads/{BRANCH}", commit, head)
    git(root, "update-ref", LIVE, commit)
    git(root, "reset", "--quiet", commit, "--", *changed)
    return True


def is_deployed(root: Path, site_url: str, page: str) -> bool:
    """Whether the live site already shows the version of a page that is on GitHub."""
    request = urllib.request.Request(f"{site_url}/{page}", headers={"Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            shown = response.read()
    except urllib.error.HTTPError as error:
        if error.code != 404:
            return False
        shown = None
    except OSError:
        return False
    return shown == live_file(root, page)
