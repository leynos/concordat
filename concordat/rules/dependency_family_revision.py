"""Read the audited checkout's HEAD revision without running repository code.

The envelope records which revision its facts describe, and it must do so
without invoking Git or any repository script. `HEAD` is read as data: a direct
SHA, a symbolic ref resolved from the git directory, or a packed ref when no
loose ref exists. Anything the reader cannot establish is a reason, never a
guessed revision.
"""

from __future__ import annotations

import re
import typing as typ

if typ.TYPE_CHECKING:
    import pathlib

_SHA: typ.Final = re.compile(r"^[0-9a-f]{40}$")


class RepositoryFacts(typ.TypedDict):
    """The audited checkout's identity and the revision the facts describe.

    `branch` is the local branch HEAD names, or None when HEAD is detached or
    cannot be read. Dependabot's `target-branch` is compared with it so an
    entry aimed at the audited branch still counts and one aimed at another
    branch does not.
    """

    path: str
    name: str | None
    revision: str | None
    ref: str | None
    branch: str | None
    revision_reason: str | None


def _git_directory(checkout: pathlib.Path) -> tuple[pathlib.Path | None, str | None]:
    """Return the checkout's Git directory, following a worktree pointer."""
    git = checkout / ".git"
    if git.is_dir():
        return git, None
    if git.is_file():
        try:
            line = git.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as error:
            return None, f"cannot read .git: {error}"
        prefix = "gitdir:"
        if line.startswith(prefix):
            return checkout / line[len(prefix) :].strip(), None
        return None, f".git is neither a directory nor a gitdir pointer: {line!r}"
    return None, "the checkout has no Git metadata"


def _common_git_directory(gitdir: pathlib.Path) -> pathlib.Path:
    """Return the shared Git directory a worktree's `commondir` names."""
    commondir = gitdir / "commondir"
    try:
        line = commondir.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return gitdir
    return (gitdir / line).resolve() if line else gitdir


def _packed_sha(line: str, ref: str) -> str | None:
    """Return the SHA a `packed-refs` line records for *ref*, if it matches."""
    if line.startswith(("#", "^")):
        return None
    parts = line.split()
    if len(parts) != 2 or parts[1] != ref:
        return None
    return parts[0] if _SHA.match(parts[0]) else None


def _packed_ref(common: pathlib.Path, ref: str) -> str | None:
    """Return a ref's SHA from `packed-refs`, when it is recorded there."""
    try:
        lines = (common / "packed-refs").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    for line in lines:
        sha = _packed_sha(line, ref)
        if sha is not None:
            return sha
    return None


def _head(gitdir: pathlib.Path) -> tuple[str | None, str | None]:
    """Return the checkout's HEAD content, or the reason it cannot be read."""
    try:
        return (gitdir / "HEAD").read_text(encoding="utf-8").strip(), None
    except (OSError, UnicodeDecodeError) as error:
        return None, f"cannot read HEAD: {error}"


def _ref_sha(common: pathlib.Path, ref: str) -> tuple[str, str | None]:
    """Return a ref's SHA and, when it is unknown, why.

    A packed ref is consulted only when no loose ref file exists. A loose ref
    that exists but cannot be read must not fall back to an older packed
    value, which would record a different revision as the audited one.

    Returns
    -------
    tuple[str, str | None]
        The SHA and None, or the empty string and the reason it is unknown.
    """
    loose = common / ref
    if not _present(loose):
        return _packed_ref(common, ref) or "", None
    try:
        return loose.read_text(encoding="utf-8").strip(), None
    except (OSError, UnicodeDecodeError) as error:
        return "", f"cannot read {ref}: {error}"


def _present(path: pathlib.Path) -> bool:
    """Return whether a directory entry exists for *path*, even a dangling link."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def revision(checkout: pathlib.Path) -> tuple[str | None, str | None, str | None]:
    """Return the checkout's HEAD revision without running repository code.

    Returns
    -------
    tuple[str | None, str | None, str | None]
        The full SHA, the symbolic ref it came from, and the reason when the
        revision is unknown. A checkout without Git metadata (a source tarball)
        is described by that reason and never guessed at.
    """
    gitdir, reason = _git_directory(checkout)
    if gitdir is None:
        return None, None, reason
    head, error = _head(gitdir)
    if head is None:
        return None, None, error
    if _SHA.match(head):
        return head, None, None
    if not head.startswith("ref:"):
        return None, None, f"HEAD is neither a SHA nor a ref: {head!r}"
    ref = head.split(":", 1)[1].strip()
    sha, reason = _ref_sha(_common_git_directory(gitdir), ref)
    if _SHA.match(sha):
        return sha, ref, None
    return None, ref, reason or f"{ref} does not name a revision"


def _branch(ref: str | None) -> str | None:
    """Return the local branch a symbolic ref names, or None.

    A detached HEAD (a raw SHA) records no ref, so the branch the checkout is
    reading is unknown rather than guessed from a remote or the current
    directory's name.

    Returns
    -------
    str | None
        The branch name when *ref* names a local branch, otherwise None.
    """
    prefix = "refs/heads/"
    return ref[len(prefix) :] if ref is not None and ref.startswith(prefix) else None


def repository(checkout: pathlib.Path) -> RepositoryFacts:
    """Return the audited checkout's identity facts."""
    sha, ref, reason = revision(checkout)
    return {
        "path": ".",
        "name": None,
        "revision": sha,
        "ref": ref,
        "branch": _branch(ref),
        "revision_reason": reason,
    }
