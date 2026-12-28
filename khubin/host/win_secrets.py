"""The Credential Manager of Windows: each secret is a "generic credential" Khubin/<name>, which only this person can read."""
from __future__ import annotations

import ctypes as C

from .win_api import Api, error

GENERIC, LOCAL_MACHINE, NOT_FOUND = 1, 2, 1168      # LOCAL_MACHINE: it stays after the logout, and does not travel to other computers

k = Api("""
advapi32  CredReadW b suup
advapi32  CredWriteW b pu
advapi32  CredDeleteW b suu
advapi32  CredFree - p
""")


class CREDENTIALW(C.Structure):                     # LastWritten is a FILETIME
    _fields_ = [("Flags", C.c_uint32), ("Type", C.c_uint32), ("TargetName", C.c_wchar_p), ("Comment", C.c_wchar_p), ("LastWritten", C.c_uint32 * 2),
                ("CredentialBlobSize", C.c_uint32), ("CredentialBlob", C.c_void_p), ("Persist", C.c_uint32), ("AttributeCount", C.c_uint32),
                ("Attributes", C.c_void_p), ("TargetAlias", C.c_wchar_p), ("UserName", C.c_wchar_p)]


def _target(name: str) -> str:
    return f"Khubin/{name}"


def get(name: str) -> str | None:
    """Raises OSError when it cannot be opened."""
    found = C.c_void_p()
    if not k.CredReadW(_target(name), GENERIC, 0, C.byref(found)):
        if C.get_last_error() == NOT_FOUND:
            return None
        raise error("the Credential Manager")
    try:
        c = CREDENTIALW.from_address(found.value)
        return C.string_at(c.CredentialBlob, c.CredentialBlobSize).decode("utf-8") if c.CredentialBlobSize else ""
    finally:
        k.CredFree(found)


def put(name: str, value: str) -> None:
    data = value.encode("utf-8")                    # at most 2,560 bytes: with more Windows refuses
    kept = C.create_string_buffer(data, len(data))
    c = CREDENTIALW(Type=GENERIC, TargetName=_target(name), CredentialBlobSize=len(data), CredentialBlob=C.addressof(kept), Persist=LOCAL_MACHINE, UserName=name)
    if not k.CredWriteW(C.byref(c), 0):
        raise error("the Credential Manager")


def delete(name: str) -> None:
    if not k.CredDeleteW(_target(name), GENERIC, 0) and C.get_last_error() != NOT_FOUND:
        raise error("the Credential Manager")
