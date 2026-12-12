# minifs

> A user-space in-memory filesystem built from scratch in pure Python — inodes, directories, permissions, locks, transactions and a file-like API.

`minifs` 是一个**完全在内存中运行的类 Unix 文件系统**。它从零实现了 inode 分配、层级目录树、权限位、建议锁（advisory locks）、文件描述符、硬链接/软链接、快照事务，以及一个模仿 Python 内置文件对象的 API。它不碰真实磁盘——所有状态都在 Python 对象里——因此非常适合用来理解文件系统内核的数据结构与语义。

## 特性

- **Inode 模型**：`Inode` 数据类保存文件类型、权限、大小、时间戳、链接数和内容；文件用 `bytearray` 存字节，目录用 `name → ino` 映射，软链接用目标字符串。
- **路径解析**：支持绝对路径、相对路径、`.` / `..`、符号链接跟随，以及逐目录的 `x` 权限检查。
- **Unix 权限**：owner/group/other 三组 `rwx` 位，root（uid 0）绕过检查，操作前强制校验。
- **建议锁**：`LockManager` 支持共享锁（读）与独占锁（写），同一 inode 上多读者并发、写者互斥，带超时与可重入。
- **文件描述符**：`open/read/write/lseek/close`，支持 `O_CREAT / O_EXCL / O_TRUNC / O_APPEND` 和 `SEEK_SET/CUR/END`。
- **链接**：硬链接（共享 inode，链接计数）与符号链接（路径解析时跟随）。
- **事务**：基于深拷贝快照，`with fs.transaction() as tx:` 正常退出自动提交，异常或显式 `rollback()` 回滚(inode 表、分配器、cwd 全部还原)。
- **Python 风格 API**：`MiniFS.open()` 返回 `MiniFile`，支持 `read/write/seek/tell/readline`、迭代、上下文管理器，以及 `read_text/write_text` 等便捷方法。

## 快速开始

```python
from minifs import MiniFS

fs = MiniFS()

# 像操作真实文件一样
fs.makedirs("/home/alice")
fs.write_text("/home/alice/hello.txt", "你好, minifs!")
assert fs.read_text("/home/alice/hello.txt") == "你好, minifs!"

# 文件对象 API
with fs.open("/home/alice/data.bin", "wb+") as f:
    f.write(b"\x00\x01\xff")
    f.seek(0)
    assert f.read() == b"\x00\x01\xff"

# 目录操作
assert fs.listdir("/home") == ["alice"]
fs.chdir("/home/alice")
assert fs.getcwd() == "/home/alice"

# 事务回滚
with fs.transaction() as tx:
    fs.write_text("/home/alice/hello.txt", "changed")
    tx.rollback()
assert fs.read_text("/home/alice/hello.txt") == "你好, minifs!"
```

底层 API（更接近系统调用）：

```python
from minifs import FileSystem, O_CREAT, O_WRONLY, O_RDONLY

fs = FileSystem(uid=1000, gid=1000)
fs.mkdir("/data")
fd = fs.open("/data/x", O_CREAT | O_WRONLY, mode=0o644)
fs.write(fd, b"hello")
fs.close(fd)

fd = fs.open("/data/x", O_RDONLY)
print(fs.read(fd))   # b'hello'
fs.close(fd)
print(fs.stat("/data/x"))
```

## 架构

```
api.py       MiniFS / MiniFile      —— Python 风格文件对象
   │
   ▼
fs.py        FileSystem             —— 路径解析、inode 分配、fd 表、目录/文件操作
   │            │           │
   │            │           └── locks.py    —— 共享/独占建议锁
   │            └────────────── permissions.py —— rwx 权限检查
   ▼
inode.py     Inode                  —— 文件/目录/软链接的数据模型
   ▲
   │
transaction.py  Transaction         —— 深拷贝快照 + commit/rollback
```

关键设计点：

- **路径解析是文件系统安全的核心**：`_resolve()` 逐段遍历目录，每段都检查 `x` 权限，并在遇到软链接时递归跟随（带循环保护由调用方负责）。
- **控制流与状态分离**：`FileSystem` 只负责内核态语义（inode、fd、权限），`MiniFS`/`MiniFile` 负责用户态的友好封装，两层可以独立测试。
- **事务用快照而非写时复制**：进入事务时深拷贝整个 inode 表，回滚时整体替换。简单、正确，适合教学和小规模数据。
- **锁的 owner 是 fd**：每个打开的文件描述符是独立的锁持有者，因此同一路径的读 fd 和写 fd 会真正冲突，而不是被当作同一 owner 重入。

## 测试

```bash
python -m unittest discover -s tests
```

37 项测试覆盖 inode 深拷贝、权限位、锁的并发语义、目录树、读写/追加/二进制、seek、truncate、硬/软链接、事务回滚、错误处理、inode 容量耗尽和多线程并发写入。

## 为什么做这个项目

文件系统是操作系统课最核心的实践之一。这个项目把教科书里的 inode、目录项、文件描述符、权限位、建议锁和日志事务全部用可读的 Python 实现了一遍，每个概念都能在代码里找到对应物，面试时可以逐层展开讲清楚「一次 write() 调用在文件系统内部到底发生了什么」。

## License

MIT
