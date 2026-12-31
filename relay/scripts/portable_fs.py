"""Nofollow reads, private state and locks for POSIX and native Windows."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path, PureWindowsPath
import re
import stat


def matches_windows_owner(owner, user, default_owner):
    # Elevated tokens can create files owned by BUILTIN\Administrators.
    return owner == user or owner == default_owner == "S-1-5-32-544"


def windows_executable(name):
    """Pin host tools to absolute PATH entries before Windows searches the working directory."""
    suffixes = (".exe", ".cmd") if name in ("npm", "codex", "claude") else (".exe",)
    cwd = Path.cwd()
    for part in os.get_exec_path():
        folder = Path(part)
        if not folder.is_absolute() or folder == cwd or "node_modules" in (p.lower() for p in folder.parts):
            continue
        for suffix in suffixes:
            binary = folder / (name + suffix)
            if binary.is_file():
                return str(binary)
    raise FileNotFoundError(name)


def executable(name):
    return windows_executable(name) if os.name == "nt" else name


def is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def valid_windows_relative(name):
    path = PureWindowsPath(name)
    # A drive-relative path, alternate stream or DOS device can redirect an open.
    return bool(path.parts) and not path.anchor and all(
        not part.endswith((" ", ".")) and not re.search(r'[:<>|"?*\x00-\x1f]', part)
        and not re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]",
                             part.split(".")[0].rstrip(), re.I)
        for part in path.parts)


def valid_relative(name):
    if os.name == "nt":
        return valid_windows_relative(name)
    p = Path(name)
    return bool(p.parts) and not p.anchor and ".." not in p.parts and "\0" not in str(p)


def mkdir_private(path, *, exist_ok=True):
    if os.name == "nt":
        _mkdir_windows(path, exist_ok)
    else:
        path.mkdir(mode=0o700, exist_ok=exist_ok)


def private(path, info):
    if is_link(info) or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1):
        return False
    if os.name == "nt":
        with _handle(path) as handle:
            return _owned(handle, private=True)
    return info.st_uid == os.getuid() and not info.st_mode & 0o077


def owned_file(fd, info):
    if os.name == "nt":
        return _owned(msvcrt.get_osfhandle(fd))
    return info.st_uid == os.getuid()


def mode(info):
    if os.name == "nt":
        # Windows only exposes the read-only attribute through chmod.
        return 0o600 if info.st_mode & stat.S_IWRITE else 0o400
    return info.st_mode & 0o777


def set_mode(fd, mode):
    if os.name != "nt":
        os.fchmod(fd, mode)
    elif not mode & stat.S_IWRITE:
        raise ValueError("읽기 전용 파일은 변경할 수 없습니다.")


@contextmanager
def leaf_path(root, name):
    """Hold parents across lstat/open. Reject links in every repository component."""
    if not valid_relative(name):
        raise ValueError("파일 경로 오류")
    parts = Path(name).parts
    if os.name == "nt":
        with ExitStack() as stack:
            parent = Path(root)
            stack.enter_context(_handle(parent, pin=True))
            for part in parts[:-1]:
                parent /= part
                stack.enter_context(_handle(parent, pin=True))
            yield parent / parts[-1], None
        return
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for part in parts[:-1]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield parts[-1], fd
    finally:
        os.close(fd)


def open_read(path, *, dir_fd=None):
    if os.name == "nt":
        return _open_fd(path)
    return os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)


def lock_folder(folder, *, shared=False, blocking=True):
    """Lock until os.close(fd). POSIX retains the 6.x directory lock protocol."""
    if os.name == "nt":
        folder = Path(folder)
        with _handle(folder, pin=True):
            fd = _open_fd(folder / ".contextduet.lock", lock=True)
    else:
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.name == "nt":
            handle = HANDLE(msvcrt.get_osfhandle(fd))
            if os.fstat(fd).st_nlink != 1 or not _owned(handle, private=True):
                raise ValueError("잠금 파일의 권한을 확인하세요.")
            flags = (0 if shared else 2) | (0 if blocking else 1)
            # OVERLAPPED, zero offset, synchronous handle.
            if not kernel.LockFileEx(handle, flags, 0, 1, 0, (HANDLE * 5)()):
                code = ctypes.get_last_error()
                if code == 33:  # ERROR_LOCK_VIOLATION
                    raise BlockingIOError("이미 잠겨 있습니다.")
                raise ctypes.WinError(code)
        else:
            import fcntl
            flags = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
            fcntl.flock(fd, flags if blocking else flags | fcntl.LOCK_NB)
        return fd
    except BaseException:
        os.close(fd)
        raise


if os.name == "nt":
    import ctypes
    from ctypes import byref, c_void_p as HANDLE, wintypes
    from functools import lru_cache
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.CreateFileW.restype = HANDLE

    def _require(ok):
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    @contextmanager
    def _handle(path, *, pin=False, read=False, lock=False):
        # FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS.
        # Withhold FILE_SHARE_DELETE for parent directories and lock files.
        access = 0x80000000 if read else 0x20080  # GENERIC_READ or READ_CONTROL + attributes
        raw = kernel.CreateFileW(str(path), access, 3 if pin or lock else 7, None,
                                 4 if lock else 3, 0x02200000, None)
        _require(raw != HANDLE(-1).value)
        handle = HANDLE(raw)
        try:
            attrs = (wintypes.DWORD * 2)()
            _require(kernel.GetFileInformationByHandleEx(handle, 9, attrs, ctypes.sizeof(attrs)))
            if attrs[0] & 0x400 or (pin and not attrs[0] & 0x10):
                raise ValueError("연결된 경로를 사용할 수 없습니다.")
            yield handle
        finally:
            kernel.CloseHandle(handle)

    def _open_fd(path, lock=False):
        with _handle(path, read=True, lock=lock) as handle:
            # Give the CRT its own non-inheritable handle.
            duplicate = HANDLE()
            process = HANDLE(-1)
            _require(kernel.DuplicateHandle(process, handle, process, byref(duplicate), 0, False, 2))
            try:
                return msvcrt.open_osfhandle(duplicate.value, os.O_RDONLY | os.O_BINARY)
            except BaseException:
                kernel.CloseHandle(duplicate)
                raise

    def _sid_text(sid):
        text = ctypes.c_wchar_p()
        _require(advapi.ConvertSidToStringSidW(sid, byref(text)))
        try:
            return text.value
        finally:
            kernel.LocalFree(text)

    TOKEN_USER = 1
    TOKEN_OWNER = 4

    @lru_cache(maxsize=2)
    def _token_sid(info_class):
        # Both TOKEN_USER and TOKEN_OWNER start with a SID pointer.
        token = HANDLE()
        _require(advapi.OpenProcessToken(HANDLE(-1), 8, byref(token)))
        try:
            size = wintypes.DWORD()
            advapi.GetTokenInformation(token, info_class, None, 0, byref(size))
            data = ctypes.create_string_buffer(size.value)
            _require(advapi.GetTokenInformation(token, info_class, data, size, byref(size)))
            return _sid_text(HANDLE.from_buffer(data))
        finally:
            kernel.CloseHandle(token)

    def _owned(handle, private=False):
        owner, dacl, descriptor = HANDLE(), HANDLE(), HANDLE()
        status = advapi.GetSecurityInfo(HANDLE(handle) if isinstance(handle, int) else handle,
                                        1, 5, byref(owner), None, byref(dacl), None, byref(descriptor))
        if status:
            raise ctypes.WinError(status)
        try:
            sid = _token_sid(TOKEN_USER)
            if not owner.value or not matches_windows_owner(_sid_text(owner), sid, _token_sid(TOKEN_OWNER)):
                return False
            if not private:
                return True
            if not dacl.value:
                return False
            # Accept ordinary grants to the user, SYSTEM and local administrators.
            # Reject unknown ACE formats rather than guessing their access rights.
            count = wintypes.WORD.from_address(dacl.value + 4).value
            for index in range(count):
                ace = HANDLE()
                _require(advapi.GetAce(dacl, index, byref(ace)))
                kind = ctypes.c_ubyte.from_address(ace.value).value
                if kind == 1:  # ACCESS_DENIED_ACE
                    continue
                if kind != 0 or _sid_text(HANDLE(ace.value + 8)) not in (sid, "S-1-5-18", "S-1-5-32-544"):
                    return False
            return True
        finally:
            kernel.LocalFree(descriptor)

    class _SecurityAttributes(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("descriptor", HANDLE), ("inherit", wintypes.BOOL)]

    def _mkdir_windows(path, exist_ok):
        # Set a protected inheritable user DACL at creation, even on Python <3.13.
        sid = _token_sid(TOKEN_USER)
        sddl = f"O:{sid}D:P(A;OICI;FA;;;{sid})"
        descriptor = HANDLE()
        _require(advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, 1, byref(descriptor), None))
        try:
            attrs = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), descriptor, False)
            if not kernel.CreateDirectoryW(str(path), byref(attrs)):
                code = ctypes.get_last_error()
                if code == 183 and not exist_ok:  # ERROR_ALREADY_EXISTS
                    raise FileExistsError(str(path))
                if code != 183:
                    raise ctypes.WinError(code)
        finally:
            kernel.LocalFree(descriptor)
