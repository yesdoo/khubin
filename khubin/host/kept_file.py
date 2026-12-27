"""Where the sign-in is kept: one file that only this person can read, on Windows locked with their Windows account as well (DPAPI).

OpenAI asks for "owner-only permissions" and an atomic write (developers.openai.com/siwc/token-sharing-open-source/sign-in, step 5). The
Credential Manager of Windows is no place for it: it takes 2,560 bytes, and the record has more than 4,000. The keychain of the Mac asks
for the person's password after every update of a program that has no certificate from Apple.

    kept = KeptFile(folder() / "chatgpt.json")
    account = Account(kept.load(), kept.save, file=kept)
"""
from __future__ import annotations

import errno
import io
import json
import os
import sys
import time
from pathlib import Path


def folder() -> Path:
    """On Windows below %LOCALAPPDATA%: %APPDATA% may be copied to other computers, and a sign-in that two of them renew ends on both. Not beside the
    log, which people send around."""
    from . import config_dir, moved

    if sys.platform == "win32" and not moved("config"):
        from .win import _local
        return _local("Account")
    return config_dir()


class KeptFile:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict | None:
        """None when there is nothing, or nothing that can be read here (a file from another computer): then they sign in again."""
        try:
            record = json.loads(_unlock(self.path.read_bytes()))
        except (OSError, ValueError):
            return None
        return record if isinstance(record, dict) else None

    def save(self, record: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = self.path.with_name(self.path.name + ".new")
        new.unlink(missing_ok=True)                             # otherwise it would keep the permissions that it had
        with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
            f.write(_lock(json.dumps(record).encode()))
            f.flush()
            os.fsync(f.fileno())                                # after a power cut the old refresh token would be worth nothing
        for wait in (0.05, 0.2, 0.5, 0):
            try:
                return os.replace(new, self.path)
            except PermissionError:                             # on Windows: a virus scanner is just looking at one of them
                if not wait:
                    raise
                time.sleep(wait)

    def take(self) -> io.IOBase | None:
        """The turn to renew the sign-in: closing what comes back gives it to the next one. None: another process has it."""
        try:
            f = open(self.path.with_name(self.path.name + ".lock"), "ab")
        except OSError:
            return io.BytesIO()                                 # a folder in which nothing can be written: then there is nothing to share
        try:
            _hold(f.fileno())
        except OSError as e:
            if e.errno not in (errno.EINVAL, errno.ENOLCK, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP):      # a network drive without locks
                f.close()
                return None
        return f


if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    def _hold(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    class _Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    _crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    _free = ctypes.WinDLL("kernel32").LocalFree
    _free.argtypes, _free.restype = [ctypes.c_void_p], ctypes.c_void_p
    for _f in (_crypt.CryptProtectData, _crypt.CryptUnprotectData):
        _f.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                       ctypes.POINTER(_Blob)]
        _f.restype = wintypes.BOOL

    def _through(call, raw: bytes) -> bytes:
        held, out = ctypes.create_string_buffer(raw, len(raw)), _Blob()
        if not call(ctypes.byref(_Blob(len(raw), held)), None, None, None, None, 1, ctypes.byref(out)):     # 1: never ask the person
            raise OSError(ctypes.get_last_error(), "Windows could not lock or unlock the sign-in")
        try:
            return ctypes.string_at(out.data, out.size)
        finally:
            _free(out.data)

    def _lock(raw: bytes) -> bytes:
        return _through(_crypt.CryptProtectData, raw)

    def _unlock(raw: bytes) -> bytes:
        return _through(_crypt.CryptUnprotectData, raw)
else:
    import fcntl

    def _hold(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _lock(raw: bytes) -> bytes:
        return raw

    _unlock = _lock
