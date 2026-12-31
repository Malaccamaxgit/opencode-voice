"""Owner-only access control for the client-token file and its folder.

On Windows, `os.open(..., 0o600)` sets no ACL. The token file inherits the
profile ACL, which also names Administrators and SYSTEM. This module sets an
explicit, protected DACL with the current user and LocalSystem only, then
reads the DACL back as SDDL and checks it. On POSIX it applies 0600 and 0700.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_SDDL_ACE = re.compile(r"\(([^()]*)\)")


def _posix_protect(path: Path) -> None:
    os.chmod(path, 0o700 if path.is_dir() else 0o600)


def _posix_protected(path: Path) -> bool:
    mode = path.stat().st_mode & 0o777
    return mode == (0o700 if path.is_dir() else 0o600)


if os.name != "nt":
    protect_path = _posix_protect
    is_protected = _posix_protected
else:
    import ctypes
    from ctypes import wintypes

    _FILE_ALL_ACCESS = 0x001F01FF
    _SE_FILE_OBJECT = 1
    _DACL_SECURITY_INFORMATION = 0x00000004
    _PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
    _SDDL_REVISION_1 = 1
    _TOKEN_QUERY = 0x0008
    _TOKEN_USER = 1
    _SECURITY_MAX_SID_SIZE = 68
    _WIN_LOCAL_SYSTEM_SID = 22
    _OBJECT_INHERIT_ACE = 0x1
    _CONTAINER_INHERIT_ACE = 0x2
    _NO_INHERITANCE = 0x0
    _TRUSTEE_IS_SID = 0
    _TRUSTEE_IS_USER = 1
    _TRUSTEE_IS_WELL_KNOWN_GROUP = 5
    _SET_ACCESS = 2
    _ERROR_INSUFFICIENT_BUFFER = 122

    class _TRUSTEE_W(ctypes.Structure):
        _fields_ = [
            ("pMultipleTrustee", ctypes.c_void_p),
            ("MultipleTrusteeOperation", ctypes.c_int),
            ("TrusteeForm", ctypes.c_int),
            ("TrusteeType", ctypes.c_int),
            ("ptstrName", ctypes.c_void_p),
        ]

    class _EXPLICIT_ACCESS_W(ctypes.Structure):
        _fields_ = [
            ("grfAccessPermissions", wintypes.DWORD),
            ("grfAccessMode", ctypes.c_int),
            ("grfInheritance", wintypes.DWORD),
            ("Trustee", _TRUSTEE_W),
        ]

    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _kernel32.GetCurrentProcess.argtypes = []
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p

    _advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    _advapi32.OpenProcessToken.restype = wintypes.BOOL
    _advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _advapi32.GetTokenInformation.restype = wintypes.BOOL
    _advapi32.CreateWellKnownSid.argtypes = [
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _advapi32.CreateWellKnownSid.restype = wintypes.BOOL
    _advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    _advapi32.SetEntriesInAclW.argtypes = [
        wintypes.ULONG,
        ctypes.POINTER(_EXPLICIT_ACCESS_W),
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _advapi32.SetEntriesInAclW.restype = wintypes.DWORD
    _advapi32.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    _advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
    ]
    _advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL

    def _current_user_sid() -> tuple[ctypes.Array, int]:
        token = wintypes.HANDLE()
        if not _advapi32.OpenProcessToken(_kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
            raise OSError(ctypes.get_last_error(), "OpenProcessToken failed")
        try:
            size = wintypes.DWORD(0)
            _advapi32.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(size))
            if size.value == 0:
                raise OSError(ctypes.get_last_error(), "GetTokenInformation size query failed")
            buffer = ctypes.create_string_buffer(size.value)
            if not _advapi32.GetTokenInformation(token, _TOKEN_USER, buffer, size.value, ctypes.byref(size)):
                raise OSError(ctypes.get_last_error(), "GetTokenInformation failed")
            # TOKEN_USER starts with SID_AND_ATTRIBUTES, whose first field is the SID pointer.
            sid = ctypes.c_void_p.from_buffer(buffer).value
            if not sid:
                raise OSError(0, "current user token holds no SID")
            return buffer, sid
        finally:
            _kernel32.CloseHandle(token)

    def _system_sid() -> tuple[ctypes.Array, int]:
        buffer = ctypes.create_string_buffer(_SECURITY_MAX_SID_SIZE)
        size = wintypes.DWORD(_SECURITY_MAX_SID_SIZE)
        if not _advapi32.CreateWellKnownSid(_WIN_LOCAL_SYSTEM_SID, None, buffer, ctypes.byref(size)):
            raise OSError(ctypes.get_last_error(), "CreateWellKnownSid failed")
        return buffer, ctypes.addressof(buffer)

    def _sid_text(psid: int) -> str:
        text = ctypes.c_void_p()
        if not _advapi32.ConvertSidToStringSidW(psid, ctypes.byref(text)):
            raise OSError(ctypes.get_last_error(), "ConvertSidToStringSidW failed")
        try:
            return ctypes.wstring_at(text.value)
        finally:
            _kernel32.LocalFree(text)

    def _dacl_sddl(path: Path) -> str:
        descriptor = ctypes.c_void_p()
        dacl = ctypes.c_void_p()
        error = _advapi32.GetNamedSecurityInfoW(
            str(path),
            _SE_FILE_OBJECT,
            _DACL_SECURITY_INFORMATION,
            None,
            None,
            ctypes.byref(dacl),
            None,
            ctypes.byref(descriptor),
        )
        if error:
            raise OSError(error, "GetNamedSecurityInfoW failed")
        try:
            text = ctypes.c_void_p()
            if not _advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                descriptor, _SDDL_REVISION_1, _DACL_SECURITY_INFORMATION, ctypes.byref(text), None
            ):
                raise OSError(ctypes.get_last_error(), "ConvertSecurityDescriptorToStringSecurityDescriptorW failed")
            try:
                return ctypes.wstring_at(text.value)
            finally:
                _kernel32.LocalFree(text)
        finally:
            _kernel32.LocalFree(descriptor)

    def _user_sid() -> str:
        buffer, sid = _current_user_sid()
        _ = buffer
        return _sid_text(sid)

    def _sddl_is_user_only(sddl: str, user_sid: str) -> bool:
        if not sddl.startswith("D:"):
            return False
        flags = sddl[2:].split("(", 1)[0]
        if "P" not in flags:
            return False
        aces = _SDDL_ACE.findall(sddl)
        if not aces:
            return False
        seen: set[str] = set()
        allowed = {user_sid, "SY", "S-1-5-18"}
        for ace in aces:
            parts = ace.split(";")
            if len(parts) != 6:
                return False
            ace_type, _ace_flags, _rights, _object, _inherit_object, trustee = parts
            # SDDL writes the built-in Administrator account (RID 500) as LA, not its full SID.
            if trustee == "LA" and user_sid.endswith("-500"):
                trustee = user_sid
            if ace_type != "A" or trustee not in allowed:
                return False
            seen.add(trustee)
        return user_sid in seen

    def is_protected(path: Path) -> bool:
        try:
            return _sddl_is_user_only(_dacl_sddl(path), _user_sid())
        except OSError:
            return False

    def protect_path(path: Path) -> None:
        if is_protected(path):
            return
        user_buffer, user_sid = _current_user_sid()
        system_buffer, system_sid = _system_sid()
        _ = user_buffer, system_buffer
        inheritance = _OBJECT_INHERIT_ACE | _CONTAINER_INHERIT_ACE if path.is_dir() else _NO_INHERITANCE
        entries = (_EXPLICIT_ACCESS_W * 2)()
        for entry, sid, trustee_type in (
            (entries[0], user_sid, _TRUSTEE_IS_USER),
            (entries[1], system_sid, _TRUSTEE_IS_WELL_KNOWN_GROUP),
        ):
            entry.grfAccessPermissions = _FILE_ALL_ACCESS
            entry.grfAccessMode = _SET_ACCESS
            entry.grfInheritance = inheritance
            entry.Trustee.pMultipleTrustee = None
            entry.Trustee.MultipleTrusteeOperation = 0
            entry.Trustee.TrusteeForm = _TRUSTEE_IS_SID
            entry.Trustee.TrusteeType = trustee_type
            entry.Trustee.ptstrName = sid
        acl = ctypes.c_void_p()
        error = _advapi32.SetEntriesInAclW(2, entries, None, ctypes.byref(acl))
        if error:
            raise OSError(error, "SetEntriesInAclW failed")
        try:
            error = _advapi32.SetNamedSecurityInfoW(
                str(path),
                _SE_FILE_OBJECT,
                _DACL_SECURITY_INFORMATION | _PROTECTED_DACL_SECURITY_INFORMATION,
                None,
                None,
                acl,
                None,
            )
            if error:
                raise OSError(error, "SetNamedSecurityInfoW failed")
        finally:
            _kernel32.LocalFree(acl)
        if not is_protected(path):
            raise PermissionError(
                f"access control list for {path} still grants access to another principal: "
                f"{_dacl_sddl(path)} user {_user_sid()}"
            )
