import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from minifs import (
    FileSystem, MiniFS, FSError, PermissionDenied, LockError,
    S_IFDIR, S_IFREG, O_RDONLY, O_WRONLY, O_RDWR, O_CREAT, O_TRUNC, O_APPEND,
    SEEK_SET, SEEK_CUR, SEEK_END, check_access,
)
from minifs.inode import Inode


class InodeTests(unittest.TestCase):
    def test_types(self):
        d = Inode(1, S_IFDIR | 0o755)
        f = Inode(2, S_IFREG | 0o644)
        self.assertTrue(d.is_dir)
        self.assertTrue(f.is_file)
        self.assertEqual(f.perm, 0o644)

    def test_copy_is_deep(self):
        node = Inode(1, S_IFREG | 0o644, data=bytearray(b"abc"), children={"x": 2})
        clone = node.copy()
        clone.data[0] = ord("Z")
        clone.children["x"] = 99
        self.assertEqual(node.data[0], ord("a"))
        self.assertEqual(node.children["x"], 2)


class PermissionTests(unittest.TestCase):
    def test_root_bypass(self):
        node = Inode(1, S_IFREG | 0o000, uid=1, gid=1)
        self.assertTrue(check_access(node, 0, 0, "rwx"))

    def test_owner_bits(self):
        node = Inode(1, S_IFREG | 0o600, uid=1, gid=2)
        self.assertTrue(check_access(node, 1, 99, "rw"))
        self.assertFalse(check_access(node, 1, 99, "x"))

    def test_group_bits(self):
        node = Inode(1, S_IFREG | 0o040, uid=1, gid=2)
        self.assertTrue(check_access(node, 5, 2, "r"))
        self.assertFalse(check_access(node, 5, 2, "w"))

    def test_other_bits(self):
        node = Inode(1, S_IFREG | 0o004, uid=1, gid=2)
        self.assertTrue(check_access(node, 9, 9, "r"))
        self.assertFalse(check_access(node, 9, 9, "w"))


class LockTests(unittest.TestCase):
    def test_two_readers(self):
        fs = FileSystem()
        fs.mkdir("/dir")
        ino = fs.open("/dir/x", O_CREAT | O_RDWR)
        fs.close(ino)
        target = fs._resolve("/dir/x")
        fs.locks.acquire(target, "r", "a")
        fs.locks.acquire(target, "r", "b")
        holders = fs.locks.holders(target)
        self.assertEqual(holders["shared"], {"a", "b"})
        fs.locks.release_all("a")
        fs.locks.release_all("b")

    def test_writer_blocks_reader(self):
        fs = FileSystem()
        fs.mkdir("/dir")
        fd = fs.open("/dir/x", O_CREAT | O_RDWR)
        fs.close(fd)
        target = fs._resolve("/dir/x")
        fs.locks.acquire(target, "w", "writer")
        with self.assertRaises(LockError):
            fs.locks.acquire(target, "r", "reader", timeout=0.05)
        fs.locks.release(target, "writer")
        fs.locks.acquire(target, "r", "reader", timeout=0.2)
        fs.locks.release(target, "reader")

    def test_reentrant_writer(self):
        fs = FileSystem()
        fs.mkdir("/dir")
        fd = fs.open("/dir/x", O_CREAT | O_RDWR)
        fs.close(fd)
        target = fs._resolve("/dir/x")
        fs.locks.acquire(target, "w", "a")
        self.assertTrue(fs.locks.acquire(target, "w", "a"))
        fs.locks.release(target, "a")
        self.assertFalse(fs.locks.is_locked(target))


class DirectoryTests(unittest.TestCase):
    def test_mkdir_listdir(self):
        fs = FileSystem()
        fs.mkdir("/home")
        fs.mkdir("/home/alice")
        self.assertIn("home", fs.listdir("/"))
        self.assertIn("alice", fs.listdir("/home"))
        self.assertTrue(fs.stat("/home")["is_dir"])

    def test_rmdir_not_empty(self):
        fs = FileSystem()
        fs.mkdir("/d")
        fd = fs.open("/d/f", O_CREAT | O_WRONLY)
        fs.close(fd)
        with self.assertRaises(FSError):
            fs.rmdir("/d")
        fs.unlink("/d/f")
        fs.rmdir("/d")
        self.assertFalse(fs.exists("/d"))

    def test_cwd_and_chdir(self):
        fs = FileSystem()
        fs.mkdir("/a")
        fs.mkdir("/a/b")
        fs.chdir("/a/b")
        self.assertEqual(fs.getcwd(), "/a/b")
        fs.chdir("..")
        self.assertEqual(fs.getcwd(), "/a")

    def test_nested_relative_paths(self):
        fs = MiniFS()
        fs.makedirs("/a/b/c")
        fs.write_text("/a/b/c/f.txt", "ok")
        self.assertEqual(fs.read_text("a/b/c/f.txt"), "ok")

    def test_mkdir_existing(self):
        fs = FileSystem()
        fs.mkdir("/d")
        with self.assertRaises(FSError):
            fs.mkdir("/d")


class FileIOTests(unittest.TestCase):
    def test_write_read(self):
        fs = MiniFS()
        fd = fs.open("/f", "w+")
        fd.write("hello")
        fd.seek(0)
        self.assertEqual(fd.read(), "hello")
        fd.close()

    def test_append(self):
        fs = MiniFS()
        with fs.open("/f", "w") as f:
            f.write("a")
        with fs.open("/f", "a") as f:
            f.write("b")
        self.assertEqual(fs.read_text("/f"), "ab")

    def test_binary(self):
        fs = MiniFS()
        fs.write_bytes("/f", b"\x00\x01\xff")
        self.assertEqual(fs.read_bytes("/f"), b"\x00\x01\xff")

    def test_seek_whence(self):
        fs = MiniFS()
        with fs.open("/f", "w+") as f:
            f.write("0123456789")
            f.seek(3, SEEK_SET)
            self.assertEqual(f.read(2), "34")
            f.seek(-2, SEEK_END)
            self.assertEqual(f.read(), "89")
            f.seek(9, SEEK_SET)
            f.write("X")
        self.assertEqual(fs.read_text("/f"), "012345678X")

    def test_truncate(self):
        fs = MiniFS()
        fs.write_text("/f", "abcdef")
        fs.raw.truncate("/f", 3)
        self.assertEqual(fs.read_text("/f"), "abc")
        fs.raw.truncate("/f", 5)
        self.assertEqual(fs.read_text("/f"), "abc\x00\x00")

    def test_readline_and_iteration(self):
        fs = MiniFS()
        fs.write_text("/f", "line1\nline2\nline3\n")
        with fs.open("/f") as f:
            self.assertEqual(f.readline(), "line1\n")
            self.assertEqual(list(f), ["line2\n", "line3\n"])

    def test_o_excl(self):
        fs = FileSystem()
        fd = fs.open("/f", O_CREAT | O_WRONLY)
        fs.close(fd)
        from minifs.fs import O_EXCL
        with self.assertRaises(FSError):
            fs.open("/f", O_CREAT | O_EXCL | O_WRONLY)

    def test_bad_fd(self):
        fs = FileSystem()
        with self.assertRaises(FSError):
            fs.read(99, 10)

    def test_read_on_writeonly(self):
        fs = MiniFS()
        with fs.open("/f", "w") as f:
            with self.assertRaises(FSError):
                f.read()

    def test_write_on_readonly(self):
        fs = MiniFS()
        fs.write_text("/f", "x")
        with fs.open("/f", "r") as f:
            with self.assertRaises(FSError):
                f.write("y")

    def test_utf8(self):
        fs = MiniFS()
        fs.write_text("/f", "你好世界")
        self.assertEqual(fs.read_text("/f"), "你好世界")


class LinkTests(unittest.TestCase):
    def test_hard_link(self):
        fs = FileSystem()
        fd = fs.open("/a", O_CREAT | O_WRONLY)
        fs.write(fd, b"data")
        fs.close(fd)
        fs.link("/a", "/b")
        self.assertEqual(fs.stat("/a")["nlink"], 2)
        fd = fs.open("/b", O_RDONLY)
        self.assertEqual(fs.read(fd), b"data")
        fs.close(fd)
        fs.unlink("/a")
        self.assertEqual(fs.stat("/b")["nlink"], 1)
        self.assertTrue(fs.exists("/b"))

    def test_symlink(self):
        fs = MiniFS()
        fs.write_text("/target", "hello")
        fs.symlink("/target", "/link")
        self.assertEqual(fs.read_text("/link"), "hello")
        self.assertEqual(fs.readlink("/link"), "/target")
        self.assertTrue(fs.stat("/link")["is_symlink"] or fs.exists("/link"))

    def test_rename(self):
        fs = MiniFS()
        fs.write_text("/a", "x")
        fs.rename("/a", "/b")
        self.assertFalse(fs.exists("/a"))
        self.assertEqual(fs.read_text("/b"), "x")


class TransactionTests(unittest.TestCase):
    def test_rollback(self):
        fs = MiniFS()
        fs.write_text("/f", "original")
        with fs.transaction() as tx:
            fs.write_text("/f", "changed")
            fs.mkdir("/tmpdir")
            tx.rollback()
        self.assertEqual(fs.read_text("/f"), "original")
        self.assertFalse(fs.exists("/tmpdir"))

    def test_commit(self):
        fs = MiniFS()
        with fs.transaction() as tx:
            fs.write_text("/f", "kept")
            tx.commit()
        self.assertEqual(fs.read_text("/f"), "kept")

    def test_exception_rolls_back(self):
        fs = MiniFS()
        fs.write_text("/f", "safe")
        def boom():
            with fs.transaction():
                fs.write_text("/f", "bad")
                raise ValueError("boom")
        with self.assertRaises(ValueError):
            boom()
        self.assertEqual(fs.read_text("/f"), "safe")

    def test_cwd_restored(self):
        fs = MiniFS()
        fs.mkdir("/d")
        with fs.transaction() as tx:
            fs.chdir("/d")
            tx.rollback()
        self.assertEqual(fs.getcwd(), "/")


class StatsTests(unittest.TestCase):
    def test_superblock(self):
        fs = MiniFS(capacity=10)
        stats = fs.stats()
        self.assertEqual(stats["total_inodes"], 10)
        self.assertEqual(stats["used_inodes"], 1)
        self.assertEqual(stats["free_inodes"], 9)
        self.assertEqual(stats["root"], 1)

    def test_capacity_exhaustion(self):
        fs = MiniFS(capacity=2)
        fs.mkdir("/d")  # 2 inodes used (root + d)
        with self.assertRaises(FSError):
            fs.mkdir("/e")


class PermissionIntegrationTests(unittest.TestCase):
    def test_nonroot_denied(self):
        fs = FileSystem(uid=1000, gid=1000)
        fs.mkdir("/secret", mode=0o700)
        # Change owner to a different user
        node = fs._inode(fs._resolve("/secret"))
        node.uid = 2000
        node.gid = 2000
        with self.assertRaises(PermissionDenied):
            fs.listdir("/secret")

    def test_mode_755_owner_access(self):
        fs = FileSystem(uid=1000, gid=1000)
        fs.mkdir("/d")
        fs.chdir("/d")
        self.assertEqual(fs.getcwd(), "/d")


class ConcurrencyTests(unittest.TestCase):
    def test_parallel_writes_are_locked(self):
        fs = MiniFS()
        fs.write_text("/f", "")
        errors = []

        def worker(ch):
            try:
                with fs.open("/f", "a") as f:
                    for _ in range(20):
                        f.write(ch)
                        time.sleep(0.0005)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(c,)) for c in "xyz"]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(fs.read_text("/f")), 60)


if __name__ == "__main__":
    unittest.main(verbosity=2)
