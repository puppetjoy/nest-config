"""Check whether an existing Broker installation covers the selected checkout."""

import re
import subprocess
import sys
from pathlib import Path


def install_current(repo: str, stamp: Path) -> bool:
    def git(*args: str) -> bytes:
        return subprocess.check_output(
            ["git", "--no-replace-objects", "-C", repo, *args],
            stderr=subprocess.DEVNULL,
        )

    try:
        installed = stamp.read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[0-9a-f]{40}", installed):
            return False
        head = git("rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
        if installed == head:
            return True

        # The last install stamp is a receipt, not a progress marker. Only
        # existing, ordinary Markdown files may differ from that receipt.
        if git("cat-file", "-t", installed) != b"commit\n":
            return False
        git("-c", "core.filemode=true", "diff-index", "--quiet", "--no-ext-diff", "--ignore-submodules=none", head, "--")
        diff = git("diff-tree", "-r", "--raw", "-z", "--no-renames", installed, head)
        if not diff:
            return True
        fields = diff.split(b"\0")
        if fields[-1] or (len(fields) - 1) % 2:
            return False
        for header, path in zip(fields[:-1:2], fields[1:-1:2]):
            parts = header.split()
            if (
                len(parts) != 5
                or parts[:2] != [b":100644", b"100644"]
                or parts[-1] != b"M"
                or not path.startswith(b"docs/")
                or not path.endswith(b".md")
            ):
                return False
        return True
    except (OSError, UnicodeError, subprocess.CalledProcessError):
        return False


if __name__ == "__main__":
    sys.exit(0 if len(sys.argv) == 3 and install_current(sys.argv[1], Path(sys.argv[2])) else 1)
