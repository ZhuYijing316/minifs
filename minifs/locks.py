"""Advisory file locks with shared (read) and exclusive (write) modes."""
import threading
import time


class LockError(Exception):
    pass


class LockManager:
    """Thread-safe advisory lock table keyed by inode number.

    Multiple readers may hold a shared lock at once. A writer requires that
    no other owner holds any lock. Locks are re-entrant for the same owner.
    """

    def __init__(self):
        self._cv = threading.Condition()
        self._shared = {}     # ino -> set of owners
        self._exclusive = {}  # ino -> owner

    def _can_acquire(self, ino, mode, owner):
        if ino in self._exclusive:
            return self._exclusive[ino] == owner and mode == "w"
        holders = self._shared.get(ino, set())
        if mode == "w":
            return not holders or holders == {owner}
        return True

    def acquire(self, ino, mode, owner, timeout=None):
        """Acquire a lock. ``mode`` is 'r' (shared) or 'w' (exclusive)."""
        if mode not in ("r", "w"):
            raise ValueError("mode must be 'r' or 'w'")
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._cv:
            while not self._can_acquire(ino, mode, owner):
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    kind = "shared" if mode == "r" else "exclusive"
                    raise LockError(f"timeout acquiring {kind} lock on inode {ino}")
                self._cv.wait(remaining)
            if mode == "r":
                self._shared.setdefault(ino, set()).add(owner)
            else:
                self._exclusive[ino] = owner
            return True

    def release(self, ino, owner):
        """Release the lock held by ``owner`` on ``ino``."""
        with self._cv:
            if self._exclusive.get(ino) == owner:
                del self._exclusive[ino]
            holders = self._shared.get(ino)
            if holders and owner in holders:
                holders.discard(owner)
                if not holders:
                    del self._shared[ino]
            self._cv.notify_all()

    def release_all(self, owner):
        """Release every lock held by ``owner`` (used on close)."""
        with self._cv:
            for ino in list(self._exclusive):
                if self._exclusive[ino] == owner:
                    del self._exclusive[ino]
            for ino in list(self._shared):
                holders = self._shared[ino]
                holders.discard(owner)
                if not holders:
                    del self._shared[ino]
            self._cv.notify_all()

    def holders(self, ino):
        """Return a snapshot of the current lock holders for ``ino``."""
        with self._cv:
            exclusive = self._exclusive.get(ino)
            shared = set(self._shared.get(ino, set()))
            return {"exclusive": exclusive, "shared": shared}

    def is_locked(self, ino):
        with self._cv:
            return ino in self._exclusive or bool(self._shared.get(ino))
