"""Snapshot-based transactions for the in-memory filesystem.

A transaction deep-copies the inode table and allocator state on creation.
Rolling back restores that snapshot, so multi-step mutations can be undone
atomically — analogous to a filesystem journal.
"""
from .inode import Inode


class Transaction:
    def __init__(self, fs):
        self.fs = fs
        self.state = "active"  # active | committed | rolledback
        self._snapshot = self._take()

    def _take(self):
        return {
            "inodes": {ino: node.copy() for ino, node in self.fs.inodes.items()},
            "next_ino": self.fs._next_ino,
            "cwd": self.fs.cwd,
        }

    def commit(self):
        if self.state != "active":
            raise RuntimeError(f"cannot commit a {self.state} transaction")
        self.state = "committed"

    def rollback(self):
        if self.state == "committed":
            raise RuntimeError("cannot roll back a committed transaction")
        if self.state == "rolledback":
            return
        snap = self._snapshot
        self.fs.inodes = snap["inodes"]
        self.fs._next_ino = snap["next_ino"]
        self.fs.cwd = snap["cwd"]
        self.state = "rolledback"

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.rollback()
        elif self.state == "active":
            self.commit()
        return False
