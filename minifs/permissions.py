"""Unix-style permission checks for minifs."""
from .inode import Inode

_R, _W, _X = 0, 1, 2
_OP_BIT = {"r": _R, "w": _W, "x": _X}


class PermissionDenied(Exception):
    pass


def check_access(inode: Inode, uid: int, gid: int, want: str) -> bool:
    """Return True when ``uid``/``gid`` may perform all ops in ``want``.

    ``want`` is a string made of 'r', 'w' and 'x'. Like Unix, uid 0 (root)
    bypasses all checks. Otherwise the owner bits, group bits or other bits
    are selected depending on the credentials.
    """
    if uid == 0:
        return True
    if uid == inode.uid:
        shift = 6
    elif gid == inode.gid:
        shift = 3
    else:
        shift = 0
    bits = inode.perm >> shift
    for op in want:
        if op not in _OP_BIT:
            raise ValueError(f"unknown permission op: {op!r}")
        bit = 1 << (2 - _OP_BIT[op])
        if not (bits & bit):
            return False
    return True


def require(inode: Inode, uid: int, gid: int, want: str) -> None:
    """Raise ``PermissionDenied`` unless access is granted."""
    if not check_access(inode, uid, gid, want):
        raise PermissionDenied(
            f"permission denied: need {want!r} on inode {inode.ino}"
        )
