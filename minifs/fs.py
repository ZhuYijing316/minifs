"""Core in-memory filesystem with inodes, paths, permissions and file descriptors."""
import errno
import time

from .inode import S_IFDIR, S_IFREG, S_IFLNK, S_IRWXU, S_IRWXG, S_IRWXO, Inode
from .permissions import require, PermissionDenied
from .locks import LockManager, LockError
from .transaction import Transaction

# Open flags
O_RDONLY = 0
O_WRONLY = 1
O_RDWR = 2
O_ACCMODE = 3
O_CREAT = 0o100
O_EXCL = 0o200
O_TRUNC = 0o1000
O_APPEND = 0o2000

# seek whence
SEEK_SET = 0
SEEK_CUR = 1
SEEK_END = 2


class FSError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(f"[errno {code}] {message}: {errno.errorcode.get(code, '')}")


def _err(code, message):
    return FSError(code, message)


class FileSystem:
    """A Unix-like filesystem that lives entirely in memory.

    Features: hierarchical directories, inode allocation, path resolution,
    permission checks, advisory locks, file descriptors, hard links,
    symlinks and snapshot transactions.
    """

    def __init__(self, uid=0, gid=0, capacity=4096):
        self.uid = uid
        self.gid = gid
        self.capacity = capacity
        self.inodes = {}
        self._next_ino = 1
        self.locks = LockManager()
        self._fds = {}
        self._next_fd = 3  # 0,1,2 conventionally stdin/stdout/stderr
        # Root directory, mode 755
        self.root = self._alloc(S_IFDIR | 0o755)
        self.cwd = self.root

    # ---- inode allocator ------------------------------------------------
    def _alloc(self, mode, uid=None, gid=None):
        if len(self.inodes) >= self.capacity:
            raise _err(errno.ENOSPC, "inode table full")
        ino = self._next_ino
        self._next_ino += 1
        node = Inode(ino=ino, mode=mode, uid=self.uid if uid is None else uid,
                     gid=self.gid if gid is None else gid)
        self.inodes[ino] = node
        return ino

    def _free(self, ino):
        del self.inodes[ino]

    def _inode(self, ino):
        try:
            return self.inodes[ino]
        except KeyError:
            raise _err(errno.ESTALE, f"stale inode {ino}")

    # ---- path resolution ------------------------------------------------
    def _split(self, path):
        if not isinstance(path, str):
            raise TypeError("path must be a string")
        if path.startswith("/"):
            start = self.root
            parts = path.split("/")[1:]
        else:
            start = self.cwd
            parts = path.split("/")
        cleaned = []
        for p in parts:
            if p in ("", "."):
                continue
            cleaned.append(p)
        return start, cleaned

    def _resolve(self, path, *, follow=True, want_parent=False):
        """Resolve path to an inode number.

        Returns ``(parent_ino, name, ino)`` when ``want_parent`` is set,
        otherwise the inode number. Symlinks are followed unless ``follow``
        is False (needed by symlink()/readlink()).
        """
        start, parts = self._split(path)
        if not parts:
            ino = start
            if want_parent:
                # parent of root is root itself
                return start, "", ino
            return ino
        cur = start
        for i, part in enumerate(parts):
            node = self._inode(cur)
            if not node.is_dir:
                raise _err(errno.ENOTDIR, f"not a directory: {part}")
            require(node, self.uid, self.gid, "x")
            if part == "..":
                parent = self._parent_of(cur)
                cur = parent if parent is not None else cur
                continue
            if part not in node.children:
                if want_parent and i == len(parts) - 1:
                    return cur, part, None
                raise _err(errno.ENOENT, f"no such file or directory: {part}")
            cur = node.children[part]
            nxt = self._inode(cur)
            if nxt.is_symlink and follow and not (want_parent and i == len(parts) - 1):
                cur = self._resolve(nxt.target)
        if want_parent:
            parent = self._parent_of(cur)
            return parent, parts[-1], cur
        return cur

    def _parent_of(self, ino):
        for node in self.inodes.values():
            if node.is_dir and ino in node.children.values():
                for name, child in node.children.items():
                    if child == ino:
                        return node.ino
        return None

    def _basename_dir(self, path):
        """Resolve the parent directory of ``path`` and return (parent_ino, name)."""
        start, parts = self._split(path)
        if not parts:
            return start, ""
        cur = start
        for part in parts[:-1]:
            node = self._inode(cur)
            if not node.is_dir:
                raise _err(errno.ENOTDIR, part)
            require(node, self.uid, self.gid, "x")
            if part == "..":
                parent = self._parent_of(cur)
                cur = parent if parent is not None else cur
            elif part in node.children:
                cur = node.children[part]
            else:
                raise _err(errno.ENOENT, part)
        parent = self._inode(cur)
        if not parent.is_dir:
            raise _err(errno.ENOTDIR, parts[-1])
        require(parent, self.uid, self.gid, "w")
        return cur, parts[-1]

    # ---- directory operations ------------------------------------------
    def mkdir(self, path, mode=0o755):
        parent_ino, name = self._basename_dir(path)
        if not name:
            raise _err(errno.EEXIST, "root already exists")
        parent = self._inode(parent_ino)
        if name in parent.children:
            raise _err(errno.EEXIST, f"file exists: {name}")
        ino = self._alloc(S_IFDIR | (mode & 0o777))
        child = self._inode(ino)
        child.nlink = 2
        parent.children[name] = ino
        parent.mtime = time.time()
        return ino

    def rmdir(self, path):
        ino = self._resolve(path, follow=False)
        node = self._inode(ino)
        if not node.is_dir:
            raise _err(errno.ENOTDIR, "not a directory")
        if node.children:
            raise _err(errno.ENOTEMPTY, "directory not empty")
        parent_ino, name = self._basename_dir(path)
        parent = self._inode(parent_ino)
        require(parent, self.uid, self.gid, "w")
        del parent.children[name]
        parent.mtime = time.time()
        self._free(ino)

    def listdir(self, path="."):
        ino = self._resolve(path)
        node = self._inode(ino)
        if not node.is_dir:
            raise _err(errno.ENOTDIR, "not a directory")
        require(node, self.uid, self.gid, "r")
        return list(node.children.keys())

    # ---- file operations ------------------------------------------------
    def open(self, path, flags=O_RDONLY, mode=0o666):
        accmode = flags & O_ACCMODE
        if accmode not in (O_RDONLY, O_WRONLY, O_RDWR):
            raise _err(errno.EINVAL, "invalid access mode")

        try:
            ino = self._resolve(path)  # follow symlinks
        except FSError as exc:
            if exc.code == errno.ENOENT and (flags & O_CREAT):
                ino = None
            else:
                raise
        node = None
        if ino is not None and ino in self.inodes:
            node = self._inode(ino)

        if flags & O_CREAT:
            if node is not None and flags & O_EXCL:
                raise _err(errno.EEXIST, "file exists (O_EXCL)")
            if node is None:
                parent_ino, name = self._basename_dir(path)
                ino = self._alloc(S_IFREG | (mode & 0o777))
                node = self._inode(ino)
                self._inode(parent_ino).children[name] = ino
                node = self._inode(ino)
        if node is None:
            raise _err(errno.ENOENT, "no such file")

        if node.is_dir and accmode != O_RDONLY:
            raise _err(errno.EISDIR, "is a directory")

        if accmode in (O_RDONLY, O_RDWR):
            require(node, self.uid, self.gid, "r")
        if accmode in (O_WRONLY, O_RDWR):
            require(node, self.uid, self.gid, "w")

        if flags & O_TRUNC:
            if accmode not in (O_WRONLY, O_RDWR):
                raise _err(errno.EINVAL, "O_TRUNC with read-only fd")
            node.data = bytearray()
            node.size = 0
            node.mtime = time.time()

        # Advisory lock for the access mode. Each fd is a distinct owner so
        # that a reader and a writer on the same path genuinely conflict.
        lock_mode = "r" if accmode == O_RDONLY else "w"
        fd = self._next_fd
        self._next_fd += 1
        self.locks.acquire(ino, lock_mode, fd)
        self._fds[fd] = {
            "ino": ino, "flags": flags, "offset": 0,
            "lock_mode": lock_mode, "owner": fd,
        }
        node.atime = time.time()
        return fd

    def close(self, fd):
        state = self._fds.pop(fd, None)
        if state is None:
            raise _err(errno.EBADF, "bad file descriptor")
        self.locks.release(state["ino"], state["owner"])

    def _fd_state(self, fd, want=None):
        try:
            state = self._fds[fd]
        except KeyError:
            raise _err(errno.EBADF, "bad file descriptor")
        if want is not None:
            mode = state["flags"] & O_ACCMODE
            if want == "r" and mode == O_WRONLY:
                raise _err(errno.EBADF, "fd not open for reading")
            if want == "w" and mode == O_RDONLY:
                raise _err(errno.EBADF, "fd not open for writing")
        return state

    def read(self, fd, size=-1):
        state = self._fd_state(fd, "r")
        node = self._inode(state["ino"])
        data = node.data
        start = state["offset"]
        if start >= len(data):
            node.atime = time.time()
            return b""
        end = len(data) if size < 0 else min(len(data), start + size)
        chunk = bytes(data[start:end])
        state["offset"] = end
        node.atime = time.time()
        return chunk

    def write(self, fd, data):
        if isinstance(data, str):
            data = data.encode("utf-8")
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("data must be bytes or str")
        state = self._fd_state(fd, "w")
        node = self._inode(state["ino"])
        flags = state["flags"]
        if flags & O_APPEND:
            state["offset"] = len(node.data)
        start = state["offset"]
        node.data[start:start + len(data)] = data
        state["offset"] = start + len(data)
        node.size = len(node.data)
        node.mtime = time.time()
        return len(data)

    def lseek(self, fd, offset, whence=SEEK_SET):
        state = self._fd_state(fd)
        node = self._inode(state["ino"])
        if whence == SEEK_SET:
            base = 0
        elif whence == SEEK_CUR:
            base = state["offset"]
        elif whence == SEEK_END:
            base = len(node.data)
        else:
            raise _err(errno.EINVAL, "invalid whence")
        pos = base + offset
        if pos < 0:
            raise _err(errno.EINVAL, "negative seek position")
        state["offset"] = pos
        return pos

    def tell(self, fd):
        return self._fd_state(fd)["offset"]

    def truncate(self, path, size):
        ino = self._resolve(path)
        node = self._inode(ino)
        require(node, self.uid, self.gid, "w")
        if size < 0:
            raise _err(errno.EINVAL, "negative size")
        if size < len(node.data):
            del node.data[size:]
        else:
            node.data.extend(b"\x00" * (size - len(node.data)))
        node.size = len(node.data)
        node.mtime = time.time()

    # ---- links ----------------------------------------------------------
    def unlink(self, path):
        parent_ino, name = self._basename_dir(path)
        parent = self._inode(parent_ino)
        if name not in parent.children:
            raise _err(errno.ENOENT, "no such file")
        ino = parent.children[name]
        node = self._inode(ino)
        if node.is_dir:
            raise _err(errno.EISDIR, "use rmdir for directories")
        del parent.children[name]
        parent.mtime = time.time()
        node.nlink -= 1
        if node.nlink <= 0:
            self._free(ino)

    def link(self, existing, newpath):
        ino = self._resolve(existing, follow=False)
        parent_ino, name = self._basename_dir(newpath)
        parent = self._inode(parent_ino)
        if name in parent.children:
            raise _err(errno.EEXIST, "file exists")
        parent.children[name] = ino
        parent.mtime = time.time()
        self._inode(ino).nlink += 1

    def symlink(self, target, linkpath):
        parent_ino, name = self._basename_dir(linkpath)
        parent = self._inode(parent_ino)
        if name in parent.children:
            raise _err(errno.EEXIST, "file exists")
        ino = self._alloc(S_IFLNK | 0o777)
        node = self._inode(ino)
        node.target = target
        node.size = len(target)
        parent.children[name] = ino
        parent.mtime = time.time()

    def readlink(self, path):
        ino = self._resolve(path, follow=False)
        node = self._inode(ino)
        if not node.is_symlink:
            raise _err(errno.EINVAL, "not a symlink")
        return node.target

    def rename(self, src, dst):
        src_parent_ino, src_name = self._basename_dir(src)
        dst_parent_ino, dst_name = self._basename_dir(dst)
        src_parent = self._inode(src_parent_ino)
        dst_parent = self._inode(dst_parent_ino)
        if src_name not in src_parent.children:
            raise _err(errno.ENOENT, "no such file")
        ino = src_parent.children[src_name]
        if dst_name in dst_parent.children and dst_name != src_name:
            del dst_parent.children[dst_name]
        del src_parent.children[src_name]
        dst_parent.children[dst_name] = ino
        src_parent.mtime = time.time()
        dst_parent.mtime = time.time()

    # ---- metadata -------------------------------------------------------
    def stat(self, path):
        ino = self._resolve(path)
        node = self._inode(ino)
        return {
            "ino": node.ino, "mode": node.mode, "nlink": node.nlink,
            "uid": node.uid, "gid": node.gid, "size": node.size,
            "atime": node.atime, "mtime": node.mtime, "ctime": node.ctime,
            "is_dir": node.is_dir, "is_file": node.is_file,
            "is_symlink": node.is_symlink,
        }

    def chmod(self, path, mode):
        ino = self._resolve(path)
        node = self._inode(ino)
        require(node, self.uid, self.gid, "w")
        node.mode = (node.mode & S_IFMT) | (mode & 0o777)
        node.ctime = time.time()

    def chown(self, path, uid, gid):
        ino = self._resolve(path)
        node = self._inode(ino)
        if self.uid != 0:
            raise PermissionDenied("only root may chown")
        node.uid = uid
        node.gid = gid
        node.ctime = time.time()

    def exists(self, path):
        try:
            self._resolve(path)
            return True
        except (FSError, PermissionDenied):
            return False

    def chdir(self, path):
        ino = self._resolve(path)
        node = self._inode(ino)
        if not node.is_dir:
            raise _err(errno.ENOTDIR, "not a directory")
        require(node, self.uid, self.gid, "x")
        self.cwd = ino

    def getcwd(self):
        if self.cwd == self.root:
            return "/"
        names = []
        cur = self.cwd
        while True:
            parent = self._parent_of(cur)
            if parent is None or parent == cur:
                break
            for name, child in self._inode(parent).children.items():
                if child == cur:
                    names.append(name)
                    break
            cur = parent
        return "/" + "/".join(reversed(names))

    # ---- transactions ---------------------------------------------------
    def transaction(self):
        return Transaction(self)

    # ---- superblock stats -----------------------------------------------
    def stats(self):
        return {
            "total_inodes": self.capacity,
            "used_inodes": len(self.inodes),
            "free_inodes": self.capacity - len(self.inodes),
            "open_fds": len(self._fds),
            "root": self.root,
        }
