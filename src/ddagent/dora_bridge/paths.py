"""Own filesystem boundary; Python 3.11 junctions are not Path symlinks."""

import os
import re
import stat
from pathlib import Path


def safe_leaf(name: str) -> None:
    if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name)
            or name.endswith((".", " "))
            or name.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL",
                                             *(f"COM{i}" for i in range(1, 10)),
                                             *(f"LPT{i}" for i in range(1, 10))}):
        raise ValueError("session/output name must be one safe directory name")


def unaliased_child(root: Path, name: str) -> Path:
    """Reject every redirected leaf, including links to a sibling session.

    The bridge owns the canonical root. Checking identity (not containment)
    prevents an in-root alias from acquiring another session's identity.
    Reparse-point rejection also covers self junctions on Windows 3.11.
    This is a boundary check, not a defense against concurrent hostile OS users.
    """
    candidate = root / name
    if os.path.normcase(str(root.resolve())) != os.path.normcase(str(root.absolute())):
        raise ValueError("session temp root was redirected")
    try:
        info = candidate.lstat()
    except FileNotFoundError:
        info = None
    if (info is not None and (stat.S_ISLNK(info.st_mode)
                             or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)):
        raise ValueError("session/output directory is a link or reparse point")
    if os.path.normcase(str(candidate.resolve())) != os.path.normcase(str(candidate.absolute())):
        raise ValueError("session/output path has a different filesystem identity")
    return candidate


def session_directory(root: Path, session_dir_id: str) -> Path:
    safe_leaf(session_dir_id)
    return unaliased_child(root, session_dir_id)
