"""Standalone macOS bootstrap and file writer. Only the worker reads client RPCs."""
import base64
from contextlib import contextmanager
import ctypes
import errno
import fcntl
import hashlib
import json
import os
import pwd
import secrets
import socket
import stat
import sys
import time

JOURNAL = ".relay-writer"
STAGE = ".relay-stage-"
LIMIT = 1024 * 1024
DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
READ = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY


def require(ok):
    if not ok:
        raise ValueError("writer identity, path or version mismatch")


def row(info):
    return [info.st_dev, info.st_ino, stat.S_IMODE(info.st_mode), stat.S_ISDIR(info.st_mode), info.st_gid]


def parts(name):
    fields = name.split("/")
    require(all(s.casefold() not in ("", ".", "..", ".git", JOURNAL, ".relay", ".agents",
                                     ".claude", ".codex") and not s.casefold().startswith(STAGE)
                and "\0" not in s for s in fields))
    return fields


@contextmanager
def directory(root, name, rows, owner, releasing=False):
    fd = os.dup(root)
    try:
        path = "."
        for segment in ([] if name == "." else parts(name)):
            path = segment if path == "." else path + "/" + segment
            child = os.open(segment, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            require(row(info)[:2] == rows[path][:2] and (releasing or info.st_uid == owner))
        yield fd
    finally:
        os.close(fd)


def put(parent, leaf, content, mode, owner=None, source=None):
    tmp = STAGE + secrets.token_hex(16)
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(content)
            f.flush()
            if owner is not None:
                lib = ctypes.CDLL(None, use_errno=True)
                if lib.fcopyfile(source, fd, None, 4):  # COPYFILE_XATTR, including resource forks
                    raise OSError(ctypes.get_errno(), "copy metadata")
                info = os.fstat(source)
                os.utime(fd, ns=(info.st_atime_ns, info.st_mtime_ns))
                os.fchown(fd, owner, info.st_gid)
            os.fchmod(fd, mode)
            os.fsync(fd)
        os.replace(tmp, leaf, src_dir_fd=parent, dst_dir_fd=parent)
    finally:
        try:
            os.unlink(tmp, dir_fd=parent)
        except FileNotFoundError:
            pass


class Writer:
    def __init__(self, root, rows, uid):
        self.root, self.rows, self.uid = root, rows, uid

    def publish(self, msg):
        name = msg["name"]
        leaf = parts(name)[-1]
        parent = os.path.dirname(name) or "."
        require(parent in self.rows and self.rows[parent][3])
        with directory(self.root, parent, self.rows, self.uid) as fd:
            try:
                info = os.stat(leaf, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                require(msg["expected"] == "missing" and msg["body"] is not None)
                mode = 0o755 if self.rows.get(name, [0, 0, 0])[2] & 0o100 else 0o644
            else:
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
                        info.st_uid == self.uid and info.st_size <= LIMIT)
                with os.fdopen(os.open(leaf, READ, dir_fd=fd), "rb") as f:
                    require(os.path.samestat(info, os.fstat(f.fileno())))
                    require(hashlib.sha256(f.read(LIMIT+1)).hexdigest() == msg["expected"])
                mode = stat.S_IMODE(info.st_mode)
            if msg["body"] is None:
                os.unlink(leaf, dir_fd=fd)
            else:
                content = base64.b64decode(msg["body"], validate=True)
                require(len(content) <= LIMIT and b"\0" not in content)
                content.decode("utf8")
                put(fd, leaf, content, mode)

    def serve(self, listener, generation, client):
        peer = ctypes.CDLL(None).getpeereid
        while True:
            conn, _ = listener.accept()
            with conn:
                try:
                    uid, gid = ctypes.c_uint(), ctypes.c_uint()
                    require(peer(conn.fileno(), ctypes.byref(uid), ctypes.byref(gid)) == 0
                            and uid.value == client)
                    deadline = time.monotonic() + 5
                    line = bytearray()
                    while len(line) < 2 * LIMIT and not line.endswith(b"\n"):
                        conn.settimeout(deadline - time.monotonic())
                        block = conn.recv(65536)
                        require(block)
                        line.extend(block)
                    require(line.endswith(b"\n"))
                    msg = json.loads(line)
                    require(msg["generation"] == generation)
                    if msg["op"] == "stop":
                        return
                    if msg["op"] == "publish":
                        self.publish(msg)
                    else:
                        require(msg["op"] == "status")
                    conn.sendall(b"ok\n")
                except (ValueError, AttributeError, TypeError, KeyError, RecursionError, OSError):
                    try:
                        conn.sendall(b"refused\n")
                    except OSError:
                        pass


def no_acl(fd):
    lib = ctypes.CDLL(None, use_errno=True)
    lib.acl_get_fd_np.restype = ctypes.c_void_p
    acl = lib.acl_get_fd_np(fd, 256)  # ACL_TYPE_EXTENDED
    if acl:
        lib.acl_free(ctypes.c_void_p(acl))
        raise ValueError("extended ACL")
    require(ctypes.get_errno() == errno.ENOENT)


def prepare(root, state):
    rows, uid, client = state["rows"], state["uid"], state["client"]
    # Seal directories top-down before opening their children. Replace originals
    # with fresh inodes so a descriptor opened before activation cannot write them.
    total = 0
    for name in sorted(rows, key=lambda s: (s != ".", s.count("/"), s)):
        expected = rows[name]
        leaf = "." if name == "." else parts(name)[-1]
        with directory(root, os.path.dirname(name) or ".", rows, uid) as parent:
            fd = os.open(leaf, DIRECTORY if expected[3] else READ, dir_fd=parent)
            try:
                info = os.fstat(fd)
                require(row(info) == expected and info.st_uid == client and
                        info.st_dev == rows["."][0] and not info.st_flags and not info.st_mode & 0o7000)
                no_acl(fd)
                if expected[3]:
                    os.fchown(fd, uid, -1)
                    os.fchmod(fd, 0o755)
                else:
                    total += info.st_size
                    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and total <= 128 * LIMIT)
                    with os.fdopen(os.dup(fd), "rb") as f:
                        data = f.read(info.st_size+1)
                    require(len(data) == info.st_size and os.fstat(fd).st_mtime_ns == info.st_mtime_ns)
                    put(parent, leaf, data, 0o755 if info.st_mode & 0o100 else 0o644, uid, fd)
            finally:
                os.close(fd)


def release(root, state):
    rows, uid, client = state["rows"], state["uid"], state["client"]
    dirs = []
    # Only directories actually sealed by this generation can contain our files.
    for name, item in rows.items():
        if not item[3]:
            continue
        try:
            with directory(root, name, rows, uid) as fd:
                if os.fstat(fd).st_uid == uid:
                    dirs.append(name)
        except (FileNotFoundError, NotADirectoryError, ValueError):
            continue
    for name in sorted(dirs, key=lambda s: (s != ".", s.count("/")), reverse=True):
        # A partially activated/released subtree can already belong to the user.
        with directory(root, os.path.dirname(name) or ".", rows, uid, releasing=True) as parent:
            fd = os.open(os.path.basename(name), DIRECTORY, dir_fd=parent)
            try:
                info = os.fstat(fd)
                require(row(info)[:2] == rows[name][:2])
                if info.st_uid == client:
                    continue
                require(info.st_uid == uid)
                for leaf in os.listdir(fd):
                    item = os.stat(leaf, dir_fd=fd, follow_symlinks=False)
                    if item.st_uid != uid or not stat.S_ISREG(item.st_mode):
                        continue
                    require(item.st_nlink == 1)
                    path = leaf if name == "." else name + "/" + leaf
                    handle = os.open(leaf, READ, dir_fd=fd)
                    try:
                        require(os.path.samestat(item, os.fstat(handle)))
                        os.fchmod(handle, rows[path][2] if path in rows else 0o600)
                        os.fchown(handle, client, rows[path][4] if path in rows else -1)
                    finally:
                        os.close(handle)
                os.fchmod(fd, rows[name][2])
                os.fchown(fd, client, -1)
            finally:
                os.close(fd)
    os.unlink(JOURNAL, dir_fd=root)


def journal(root):
    with os.fdopen(os.open(JOURNAL, READ, dir_fd=root), "rb") as f:
        info = os.fstat(f.fileno())
        require(info.st_uid == 0 and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and not info.st_mode & 0o022)
        state = json.load(f)
    require(state["rows"]["."][:2] == row(os.fstat(root))[:2])
    return state


def launch(root, state, listener):
    uid = state["uid"]
    pid = os.fork()
    if pid == 0:
        try:
            os.fchdir(root)
            os.chroot(".")
            os.chdir("/")
            os.setgroups([])
            os.setgid(uid)
            os.setuid(uid)
            require(os.getuid() == os.geteuid() == uid and uid != 0)
            Writer(root, state["rows"], uid).serve(listener, state["generation"], state["client"])
        except BaseException:
            os._exit(1)
        os._exit(0)
    listener.close()
    # A crash must not silently make the worktree writable.
    if os.waitpid(pid, 0)[1] == 0:
        release(root, state)


def main(path, store, generation, client, action, digest):
    require(os.getuid() == 0 and int(client) > 0 and os.path.realpath(path) == path)
    root = os.open(path, DIRECTORY)
    fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if action == "recover":
        state = journal(root)
        require(state["client"] == int(client) and state["generation"] == generation)
        release(root, state)
        return
    require(action == "start" and len(generation) == 24 and generation.isalnum())
    for folder in (os.path.dirname(path), store):
        fd = os.open(folder, DIRECTORY)
        info = os.fstat(fd)
        require(info.st_uid == int(client) and not info.st_mode & 0o077)
        no_acl(fd)
        os.close(fd)
    os.chdir(store)
    with os.fdopen(os.open(".writer-plan", READ), "rb") as f:
        require(stat.S_ISREG(os.fstat(f.fileno()).st_mode))
        raw = f.read(16 * LIMIT)
    require(hashlib.sha256(raw).hexdigest() == digest)
    rows = json.loads(raw)
    require(row(os.fstat(root)) == rows["."] and os.fstat(root).st_uid == int(client))
    for name in rows:
        if name != ".":
            parts(name)
    require(stat.S_ISDIR(os.stat(".git", dir_fd=root, follow_symlinks=False).st_mode))
    uid = 80000000 + secrets.randbelow(10000000)
    try:
        pwd.getpwuid(uid)
    except KeyError:
        pass
    else:
        raise ValueError("uid already used")
    state = dict(rows=rows, uid=uid, client=int(client), generation=generation)
    with socket.socket(socket.AF_UNIX) as listener:
        os.umask(0o111)  # the enclosing directory is private to the client
        listener.bind(".writer-" + generation)
        listener.listen(8)
        fd = os.open(JOURNAL, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644, dir_fd=root)
        with os.fdopen(fd, "w") as f:
            json.dump(state, f)
            f.flush()
            os.fchmod(fd, 0o444)
            os.fsync(fd)
        try:
            prepare(root, state)
        except BaseException:
            release(root, state)
            raise
        if os.fork():
            os._exit(0)
        os.setsid()
        null = os.open("/dev/null", os.O_RDWR)
        for target in range(3):
            os.dup2(null, target)
        os.close(null)
        launch(root, state, listener)


if __name__ == "__main__":
    main(*sys.argv[1:])
