"""Links from the page to the code in the pipeline's GitHub or GitLab repository (`repo:` in the spec)."""
import os
import re
import subprocess
from pathlib import Path, PurePosixPath
from urllib.parse import quote

REPO_URL_RE = re.compile(r"^https?://[^\s\"'<>`@?#/]+(/[^\s\"'<>`@?#]*)?$")   # no user:password@, ?query or #part


def source_link(repo, project):
    """For a spec's `repo:` (the project's GitHub or GitLab address, or {url: ..., ref: ...}), a function giving the
    web address of a file and line shown on the page (None for a file outside the project); None without `repo:`.

    Without a `ref:` the links go to the commit the project is at, if that commit is on a branch you have pushed
    (so the lines match the code on the page), else to the repository's default branch. Raises ValueError for a
    `repo:` that isn't a web address, or a `ref:` that isn't a non-empty string."""
    if repo is None:
        return None
    url, ref = (repo.get("url"), repo.get("ref")) if isinstance(repo, dict) else (repo, None)
    if not isinstance(url, str) or not REPO_URL_RE.match(url.strip()) or re.search(r"/(tree|blob)/", url):
        raise ValueError(f"repo must be the web address of the pipeline's repository, such as "
                         f"https://github.com/me/pipeline (no user name or password, and not a page within it), "
                         f"not {url!r}")
    if ref is not None and (not isinstance(ref, str) or not ref.strip()):
        raise ValueError(f"repo's ref must be a branch, tag or commit, not {ref!r}")
    url = url.strip().rstrip("/")
    url = url[:-4] if url.endswith(".git") else url
    within = PurePosixPath(_git(project, "rev-parse", "--show-prefix") or "")   # the project may be a folder in it
    if ref is None:
        head = _git(project, "rev-parse", "HEAD")
        ref = head if head and _git(project, "branch", "-r", "--contains", head) else "HEAD"
    ref = ref.strip()
    blob = f"{url}/-/blob/" if "gitlab" in url.split("/")[2].lower() else f"{url}/blob/"

    def link(file, line=None):
        if Path(file).is_absolute() or file.startswith(".."):
            return None
        return blob + quote(f"{ref}/{within / file}") + (f"#L{line}" if line else "")
    return link


def _git(folder, *args):
    """A git command's output in `folder`, or None if it isn't a repository (or git isn't installed)."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE")}   # as set in a git hook
    try:
        out = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=10, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None
