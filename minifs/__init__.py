"""minifs — a user-space in-memory filesystem built from scratch in Python.

It implements inodes, a hierarchical directory tree, Unix-style permission
bits, advisory file locks, file descriptors, hard/soft links, snapshot
transactions and a Python file-like API — all without touching the real disk.

    from minifs import MiniFS
    fs = MiniFS()
    fs.write_text("/hello.txt", "hi")
    assert fs.read_text("/hello.txt") == "hi"
"""
from .inode import (
    Inode, S_IFMT, S_IFDIR, S_IFREG, S_IFLNK,
    S_IRUSR, S_IWUSR, S_IXUSR, S_IRGRP, S_IWGRP, S_IXGRP,
    S_IROTH, S_IWOTH, S_IXOTH,
)
from .permissions import check_access, require, PermissionDenied
from .locks import LockManager, LockError
from .transaction import Transaction
from .fs import (
    FileSystem, FSError,
    O_RDONLY, O_WRONLY, O_RDWR, O_CREAT, O_EXCL, O_TRUNC, O_APPEND,
    SEEK_SET, SEEK_CUR, SEEK_END,
)
from .api import MiniFS, MiniFile

__all__ = [
    "Inode", "S_IFMT", "S_IFDIR", "S_IFREG", "S_IFLNK",
    "check_access", "require", "PermissionDenied",
    "LockManager", "LockError", "Transaction",
    "FileSystem", "FSError", "MiniFS", "MiniFile",
]
__version__ = "0.1.0"
