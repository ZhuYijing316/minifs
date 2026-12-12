"""Inode model for minifs — regular files, directories and symlinks."""
from dataclasses import dataclass, field
import time

# File type bits (stored in the high bits of ``mode``)
S_IFMT = 0o170000
S_IFDIR = 0o040000
S_IFREG = 0o100000
S_IFLNK = 0o120000

# Permission bits
S_IRUSR, S_IWUSR, S_IXUSR = 0o400, 0o200, 0o100
S_IRGRP, S_IWGRP, S_IXGRP = 0o040, 0o020, 0o010
S_IROTH, S_IWOTH, S_IXOTH = 0o004, 0o002, 0o001
S_IRWXU = S_IRUSR | S_IWUSR | S_IXUSR
S_IRWXG = S_IRGRP | S_IWGRP | S_IXGRP
S_IRWXO = S_IROTH | S_IWOTH | S_IXOTH


@dataclass
class Inode:
    """An in-memory inode.

    Regular files keep their bytes in ``data``; directories keep a
    ``name -> inode number`` mapping in ``children``; symlinks keep the
    target path string in ``target``.
    """

    ino: int
    mode: int
    nlink: int = 1
    uid: int = 0
    gid: int = 0
    size: int = 0
    atime: float = field(default_factory=time.time)
    mtime: float = field(default_factory=time.time)
    ctime: float = field(default_factory=time.time)
    data: bytearray = field(default_factory=bytearray)
    children: dict = field(default_factory=dict)
    target: str = ""

    @property
    def file_type(self):
        return self.mode & S_IFMT

    @property
    def is_dir(self):
        return self.file_type == S_IFDIR

    @property
    def is_file(self):
        return self.file_type == S_IFREG

    @property
    def is_symlink(self):
        return self.file_type == S_IFLNK

    @property
    def perm(self):
        return self.mode & 0o777

    def __repr__(self):
        kind = "dir" if self.is_dir else "link" if self.is_symlink else "file"
        return f"<Inode {self.ino} {kind} {oct(self.perm)} {self.size}B>"

    def copy(self):
        """Deep copy for transaction snapshots."""
        return Inode(
            ino=self.ino, mode=self.mode, nlink=self.nlink,
            uid=self.uid, gid=self.gid, size=self.size,
            atime=self.atime, mtime=self.mtime, ctime=self.ctime,
            data=bytearray(self.data), children=dict(self.children),
            target=self.target,
        )
