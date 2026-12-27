"""The channel for the `khubin` command on Windows: a named pipe that only this person may open."""
from __future__ import annotations

import ctypes as C
import time
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from . import AlreadyRunning, NotRunning
from .win_api import Api, error

if TYPE_CHECKING:               # see unix.py
    import asyncio

GENERIC_READ_WRITE, OPEN_EXISTING, FILE_FLAG_OVERLAPPED = 0xC0000000, 3, 0x40000000
ANONYMOUS = 0x00100000                              # SECURITY_SQOS_PRESENT, SECURITY_ANONYMOUS: whoever waits at the other end cannot act in our name
REJECT_REMOTE = 0x8                                 # nobody comes in over the network
NOT_FOUND, BROKEN, PIPE_BUSY, NO_DATA, NOT_CONNECTED, ABORTED, IO_PENDING = 2, 109, 231, 232, 233, 995, 997
WAIT_TIMEOUT, INFINITE = 258, 0xFFFFFFFF
TOKEN_QUERY, TOKEN_USER, SE_KERNEL_OBJECT, OWNER = 8, 1, 6, 1
CHUNK = 65536

k = Api("""
kernel32  CreateFileW h suupuuh
kernel32  WaitNamedPipeW b su
kernel32  ReadFile b hpupp
kernel32  WriteFile b hpupp
kernel32  CreateEventW h pbbp
kernel32  WaitForSingleObject u hu
kernel32  GetOverlappedResult b hppb
kernel32  CancelIoEx b hp
kernel32  CloseHandle b h
kernel32  LocalFree h h
advapi32  OpenProcessToken b hup
advapi32  GetTokenInformation b hupup
advapi32  ConvertSidToStringSidW b pp
advapi32  ConvertStringSecurityDescriptorToSecurityDescriptorW b supp
advapi32  GetSecurityInfo u hiuppppp
""")


class SECURITY_ATTRIBUTES(C.Structure):
    _fields_ = [("nLength", C.c_uint32), ("lpSecurityDescriptor", C.c_void_p), ("bInheritHandle", C.c_int32)]


class OVERLAPPED(C.Structure):
    _fields_ = [("Internal", C.c_size_t), ("InternalHigh", C.c_size_t), ("Offset", C.c_uint32), ("OffsetHigh", C.c_uint32), ("hEvent", C.c_void_p)]


def _written(sid: int | None) -> str:
    text = C.c_void_p()
    if not k.ConvertSidToStringSidW(sid, C.byref(text)):
        raise error("no name for a person")
    try:
        return C.wstring_at(text.value)
    finally:
        k.LocalFree(text)


def me() -> str:
    """The person whose process this is, as Windows writes it: S-1-5-21-..."""
    token, size = C.c_void_p(), C.c_uint32()
    if not k.OpenProcessToken(-1, TOKEN_QUERY, C.byref(token)):
        raise error("who are we?")
    try:
        k.GetTokenInformation(token, TOKEN_USER, None, 0, C.byref(size))
        data = C.create_string_buffer(size.value)
        if not k.GetTokenInformation(token, TOKEN_USER, data, size, C.byref(size)):
            raise error("who are we?")
        return _written(C.c_void_p.from_buffer(data).value)
    finally:
        k.CloseHandle(token)


def _owner(handle: int) -> str:
    sid, whole = C.c_void_p(), C.c_void_p()
    if k.GetSecurityInfo(handle, SE_KERNEL_OBJECT, OWNER, C.byref(sid), None, None, None, C.byref(whole)):
        return ""
    try:
        return _written(sid.value)
    finally:
        k.LocalFree(whole)


class OnlyMe:
    """What a new object needs to belong to this person and to let in nobody else, not even the administrators."""

    def __init__(self) -> None:
        self._descriptor, person = C.c_void_p(), me()
        if not k.ConvertStringSecurityDescriptorToSecurityDescriptorW(f"O:{person}D:P(A;;GA;;;{person})", 1, C.byref(self._descriptor), None):
            raise error("who may come in?")
        self._attributes = SECURITY_ATTRIBUTES(C.sizeof(SECURITY_ATTRIBUTES), self._descriptor, False)
        self.address = C.addressof(self._attributes)

    def close(self) -> None:
        k.LocalFree(self._descriptor)


async def serve(name: str, handler: Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]], limit: int) -> Any:
    import _winapi
    import asyncio
    from asyncio import windows_events, windows_utils

    only_me = OnlyMe()

    class Pipes(windows_events.PipeServer):
        """asyncio opens its pipes without saying who may use them, and then everybody on this computer can read."""

        def _server_pipe_handle(self, first: bool) -> Any:
            if self.closed():
                return None
            access = _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_OVERLAPPED | (_winapi.FILE_FLAG_FIRST_PIPE_INSTANCE if first else 0)
            pipe = windows_utils.PipeHandle(_winapi.CreateNamedPipe(self._address, access, REJECT_REMOTE, _winapi.PIPE_UNLIMITED_INSTANCES,
                                                                    CHUNK, CHUNK, _winapi.NMPWAIT_WAIT_FOREVER, only_me.address))
            self._free_instances.add(pipe)
            return pipe

        def close(self) -> None:
            super().close()
            only_me.close()
            only_me.close = lambda: None

        __del__ = close

    def visitor() -> asyncio.StreamReaderProtocol:
        return asyncio.StreamReaderProtocol(asyncio.StreamReader(limit), handler)

    usual, windows_events.PipeServer = windows_events.PipeServer, Pipes     # start_serving_pipe takes the one of this name, before it first waits
    try:
        return (await asyncio.get_running_loop().start_serving_pipe(visitor, name))[0]
    except PermissionError as e:                    # what CreateNamedPipe answers when somebody has a pipe of this name
        raise AlreadyRunning from e
    finally:
        windows_events.PipeServer = usual


class Line:
    """The channel, from the side of the `khubin` command."""

    def __init__(self, name: str, timeout: float | None):
        self._timeout, self._rest = timeout, b""
        self._handle = self._open(name)
        self._event = k.CreateEventW(None, True, False, None)
        if _owner(self._handle) != me():
            self.close()
            raise OSError("another person of this computer has put a pipe in the place of ours")

    def _open(self, name: str) -> int:
        end = time.monotonic() + (5 if self._timeout is None else self._timeout)
        while (handle := k.CreateFileW(name, GENERIC_READ_WRITE, 0, None, OPEN_EXISTING, FILE_FLAG_OVERLAPPED | ANONYMOUS, None)) == C.c_void_p(-1).value:
            why = C.get_last_error()
            if why == NOT_FOUND:
                raise NotRunning
            if why != PIPE_BUSY:
                raise error("the Khubin that runs lets nobody in")
            left = end - time.monotonic()           # all its pipes have a visitor, and the next one is there in a moment
            if left <= 0:
                raise TimeoutError("the Khubin that runs does not open")
            k.WaitNamedPipeW(name, max(1, round(left * 1000)))
        return handle

    def settimeout(self, seconds: float | None) -> None:
        self._timeout = seconds

    def _pass(self, what: Any, data: Any, size: int) -> int:
        """Read or write once. How many bytes it were: 0 when the other end has gone."""
        done, o = C.c_uint32(), OVERLAPPED(hEvent=self._event)
        good = what(self._handle, data, size, None, C.byref(o))
        if not good and C.get_last_error() == IO_PENDING:
            wait = INFINITE if self._timeout is None else round(self._timeout * 1000)
            late = False
            while k.WaitForSingleObject(self._event, min(wait, 200)) == WAIT_TIMEOUT:       # in pieces, or Ctrl+C would have to wait too
                if wait != INFINITE and (wait := wait - 200) <= 0:
                    late = True
                    k.CancelIoEx(self._handle, C.byref(o))
                    break
            good = k.GetOverlappedResult(self._handle, C.byref(o), C.byref(done), True)
            if late and not good and C.get_last_error() == ABORTED:
                raise TimeoutError("the Khubin that runs does not answer")
        elif good:
            good = k.GetOverlappedResult(self._handle, C.byref(o), C.byref(done), True)
        if not good:
            if C.get_last_error() in (BROKEN, NO_DATA, NOT_CONNECTED):
                return 0
            raise error("the line to Khubin")
        return done.value

    def _more(self) -> bool:
        data = C.create_string_buffer(CHUNK)
        n = self._pass(k.ReadFile, data, CHUNK)
        self._rest += data.raw[:n]
        return n > 0

    def readline(self) -> bytes:
        while b"\n" not in self._rest and self._more():
            pass
        return self._take(self._rest.find(b"\n") + 1 or len(self._rest))

    def read(self, n: int = -1) -> bytes:
        while (n < 0 or len(self._rest) < n) and self._more():
            pass
        return self._take(len(self._rest) if n < 0 else n)

    def _take(self, n: int) -> bytes:
        out, self._rest = self._rest[:n], self._rest[n:]
        return out

    def write(self, data: bytes) -> int:
        buffer, sent = C.create_string_buffer(data, len(data)), 0
        while sent < len(data):
            if not (n := self._pass(k.WriteFile, C.addressof(buffer) + sent, len(data) - sent)):
                raise BrokenPipeError("Khubin has gone")
            sent += n
        return sent

    def flush(self) -> None:
        pass                                        # nothing is kept back

    def close(self) -> None:
        for handle in (self._handle, self._event):
            k.CloseHandle(handle)
        self._handle = self._event = None
