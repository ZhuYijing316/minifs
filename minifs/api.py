"""Python-like file API on top of the in-memory FileSystem.

``MiniFS.open()`` returns a ``MiniFile`` object that behaves much like a
builtin file object: read/write/seek/tell/close, iteration over lines, and
the context-manager protocol.
"""
from .fs import (
    FileSystem, O_RDONLY, O_WRONLY, O_RDWR, O_CREAT, O_TRUNC, O_APPEND,
    SEEK_SET, SEEK_CUR, SEEK_END,
)

# Map text-mode strings to low-level flags
_MODE_FLAGS = {
    "r": O_RDONLY,
    "rb": O_RDONLY,
    "w": O_WRONLY | O_CREAT | O_TRUNC,
    "wb": O_WRONLY | O_CREAT | O_TRUNC,
    "a": O_WRONLY | O_CREAT | O_APPEND,
    "ab": O_WRONLY | O_CREAT | O_APPEND,
    "r+": O_RDWR,
    "rb+": O_RDWR,
    "w+": O_RDWR | O_CREAT | O_TRUNC,
    "wb+": O_RDWR | O_CREAT | O_TRUNC,
    "a+": O_RDWR | O_CREAT | O_APPEND,
    "ab+": O_RDWR | O_CREAT | O_APPEND,
}


class MiniFile:
    """A file-like object backed by a minifs file descriptor."""

    def __init__(self, fs: FileSystem, path: str, mode: str = "r"):
        if mode not in _MODE_FLAGS:
            raise ValueError(f"invalid mode: {mode!r}")
        self._fs = fs
        self._path = path
        self._mode = mode
        self._binary = "b" in mode
        self._fd = fs.open(path, _MODE_FLAGS[mode])
        self._closed = False

    def _check(self):
        if self._closed:
            raise ValueError("I/O operation on closed file")

    @property
    def name(self):
        return self._path

    @property
    def mode(self):
        return self._mode

    @property
    def closed(self):
        return self._closed

    def readable(self):
        return "r" in self._mode or "+" in self._mode

    def writable(self):
        return "w" in self._mode or "a" in self._mode or "+" in self._mode

    def seekable(self):
        return True

    def read(self, size=-1):
        self._check()
        data = self._fs.read(self._fd, size)
        return data if self._binary else data.decode("utf-8")

    def write(self, text):
        self._check()
        if not self._binary and isinstance(text, str):
            text = text.encode("utf-8")
        elif self._binary and isinstance(text, str):
            raise TypeError("a bytes-like object is required, not 'str'")
        return self._fs.write(self._fd, text)

    def seek(self, offset, whence=SEEK_SET):
        self._check()
        return self._fs.lseek(self._fd, offset, whence)

    def tell(self):
        self._check()
        return self._fs.tell(self._fd)

    def truncate(self, size=None):
        self._check()
        if size is None:
            size = self.tell()
        self._fs.truncate(self._path, size)

    def flush(self):
        self._check()  # in-memory: writes are immediate

    def close(self):
        if not self._closed:
            self._fs.close(self._fd)
            self._closed = True

    def readline(self, size=-1):
        self._check()
        out = bytearray()
        while size < 0 or len(out) < size:
            chunk = self._fs.read(self._fd, 1)
            if not chunk:
                break
            out.extend(chunk)
            if chunk == b"\n":
                break
        return bytes(out) if self._binary else bytes(out).decode("utf-8")

    def readlines(self):
        lines = []
        while True:
            line = self.readline()
            if not line:
                break
            lines.append(line)
        return lines

    def __iter__(self):
        return self

    def __next__(self):
        line = self.readline()
        if not line:
            raise StopIteration
        return line

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def __repr__(self):
        state = "closed" if self._closed else "open"
        return f"<MiniFile {self._path!r} mode={self._mode!r} {state}>"


class MiniFS:
    """High-level filesystem facade mimicking ``os``/``io`` conventions."""

    def __init__(self, uid=0, gid=0, capacity=4096):
        self.raw = FileSystem(uid=uid, gid=gid, capacity=capacity)

    def open(self, path, mode="r"):
        return MiniFile(self.raw, path, mode)

    def mkdir(self, path, mode=0o755):
        return self.raw.mkdir(path, mode)

    def makedirs(self, path, mode=0o755, exist_ok=False):
        parts = [p for p in path.split("/") if p]
        cur = ""
        for part in parts:
            cur = cur + "/" + part if cur else part
            if self.raw.exists(cur):
                if not exist_ok:
                    raise FileExistsError(cur)
                continue
            self.raw.mkdir(cur, mode)

    def rmdir(self, path):
        self.raw.rmdir(path)

    def listdir(self, path="."):
        return self.raw.listdir(path)

    def remove(self, path):
        self.raw.unlink(path)

    unlink = remove

    def rename(self, src, dst):
        self.raw.rename(src, dst)

    def stat(self, path):
        return self.raw.stat(path)

    def exists(self, path):
        return self.raw.exists(path)

    def chmod(self, path, mode):
        self.raw.chmod(path, mode)

    def chown(self, path, uid, gid):
        self.raw.chown(path, uid, gid)

    def symlink(self, target, linkpath):
        self.raw.symlink(target, linkpath)

    def readlink(self, path):
        return self.raw.readlink(path)

    def chdir(self, path):
        self.raw.chdir(path)

    def getcwd(self):
        return self.raw.getcwd()

    def transaction(self):
        return self.raw.transaction()

    def stats(self):
        return self.raw.stats()

    # Convenience: read/write whole files in one call
    def read_text(self, path):
        with self.open(path, "r") as fh:
            return fh.read()

    def write_text(self, path, text):
        with self.open(path, "w") as fh:
            return fh.write(text)

    def read_bytes(self, path):
        with self.open(path, "rb") as fh:
            return fh.read()

    def write_bytes(self, path, data):
        with self.open(path, "wb") as fh:
            return fh.write(data)
