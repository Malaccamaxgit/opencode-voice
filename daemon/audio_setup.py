"""Resolve ``audioSetup: auto`` from the Windows render endpoint form factor.

PortAudio reports the Windows default host API as MME, which does not expose the endpoint form
factor. This module reads ``PKEY_Device_FormFactor`` through the Core Audio COM interfaces with
ctypes. Only headphones and headsets keep the voice stop command path; every other form factor,
and any failure or unknown device, uses the safer speakers behaviour.
"""

from __future__ import annotations

import ctypes
import sys
import uuid
from ctypes import wintypes
from typing import Any

# EndpointFormFactor values from the Windows Core Audio headers.
FORM_FACTOR_HEADPHONES = 3
FORM_FACTOR_HEADSET = 5

# Headphones and a headset are the only forms that keep the voice stop command path. Speakers,
# line level, HDMI/DisplayPort displays, digital outputs, and unknown forms use speakers mode.
HEADPHONES_FORM_FACTORS = frozenset({FORM_FACTOR_HEADPHONES, FORM_FACTOR_HEADSET})

_WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(text: str) -> _GUID:
    return _GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]


class _PROPVARIANT(ctypes.Structure):
    # VARTYPE (2), three reserved words (6), then a 16-byte union on 64-bit Windows.
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
        ("wReserved2", ctypes.c_ushort),
        ("wReserved3", ctypes.c_ushort),
        ("value", ctypes.c_uint64),
        ("extra", ctypes.c_uint64),
    ]


_CLSID_MMDEVICE_ENUMERATOR = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
_IID_IMMDEVICE_ENUMERATOR = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
_PKEY_DEVICE_FORM_FACTOR = _PROPERTYKEY(_guid("1DA5D803-D492-4EDD-8C23-E0C0FFEE7F0E"), 0)
_PKEY_DEVICE_FRIENDLY_NAME = _PROPERTYKEY(_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)

_CLSCTX_ALL = 23
_STGM_READ = 0
_E_RENDER = 0
_E_CONSOLE = 0
_DEVICE_STATE_ACTIVE = 1
_VT_UI4 = 19
_VT_BSTR = 8
_VT_LPWSTR = 31
_RPC_E_CHANGED_MODE = 0x80010106


def setup_for_form_factor(form_factor: int | None) -> str:
    """Map a Core Audio EndpointFormFactor to the effective audioSetup value."""
    return "headphones" if form_factor in HEADPHONES_FORM_FACTORS else "speakers"


def resolve_audio_setup(setting: object, output_device: object = "default") -> str:
    """Return headphones or speakers. Explicit settings win; auto detects the output endpoint."""
    value = str(setting or "auto").strip().lower()
    if value in ("headphones", "speakers"):
        return value
    return detect_output_setup(str(output_device or "default"))


def detect_output_setup(output_device: str = "default") -> str:
    """Resolve the effective setup for auto. Any failure or unknown form uses speakers."""
    if sys.platform != "win32":
        return "speakers"
    try:
        form_factor = _windows_render_form_factor(output_device)
    except Exception:
        form_factor = None
    return setup_for_form_factor(form_factor)


def _com_call(ptr: int, index: int, restype: Any, argtypes: tuple[Any, ...], *args: Any) -> Any:
    vtable = ctypes.cast(ctypes.c_void_p(ptr), ctypes.POINTER(ctypes.c_void_p))[0]
    address = ctypes.cast(ctypes.c_void_p(vtable), ctypes.POINTER(ctypes.c_void_p))[index]
    prototype = _WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return prototype(address)(ctypes.c_void_p(ptr), *args)


def _release(ptr: int | None) -> None:
    if ptr:
        try:
            _com_call(ptr, 2, ctypes.c_uint32, ())
        except Exception:
            pass


def _read_property(store: int, key: _PROPERTYKEY) -> tuple[int, Any]:
    """Return (VARTYPE, value) from IPropertyStore::GetValue, or (0, None) when unavailable."""
    ole32 = ctypes.WinDLL("ole32")
    ole32.PropVariantClear.argtypes = [ctypes.POINTER(_PROPVARIANT)]
    value = _PROPVARIANT()
    hresult = _com_call(
        store,
        5,
        ctypes.c_int32,
        (ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT)),
        ctypes.byref(key),
        ctypes.byref(value),
    )
    if hresult != 0:
        return 0, None
    try:
        if value.vt == _VT_UI4:
            return value.vt, int(ctypes.c_uint32.from_address(ctypes.addressof(value) + 8).value)
        if value.vt in (_VT_LPWSTR, _VT_BSTR):
            pointer = ctypes.cast(ctypes.addressof(value) + 8, ctypes.POINTER(ctypes.c_wchar_p))
            return value.vt, pointer[0] or ""
        return value.vt, None
    finally:
        ole32.PropVariantClear(ctypes.byref(value))


def _read_device(device: int) -> tuple[str | None, int | None]:
    store = ctypes.c_void_p()
    hresult = _com_call(
        device, 4, ctypes.c_int32, (wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)), _STGM_READ, ctypes.byref(store)
    )
    if hresult != 0 or not store.value:
        return None, None
    try:
        form_vt, form_value = _read_property(store.value, _PKEY_DEVICE_FORM_FACTOR)
        name_vt, name_value = _read_property(store.value, _PKEY_DEVICE_FRIENDLY_NAME)
        name = str(name_value).strip() if name_vt in (_VT_LPWSTR, _VT_BSTR) and name_value else None
        form = int(form_value) if form_vt == _VT_UI4 and isinstance(form_value, int) else None
        return name, form
    finally:
        _release(store.value)


def _windows_render_form_factor(output_device: str) -> int | None:
    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_int32
    ole32.CoUninitialize.argtypes = []
    ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(_GUID),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoCreateInstance.restype = ctypes.c_int32

    result = ole32.CoInitializeEx(None, 0)  # COINIT_MULTITHREADED
    uninitialise = result in (0, 1)
    if not uninitialise and (result & 0xFFFFFFFF) != _RPC_E_CHANGED_MODE:
        return None
    enumerator = ctypes.c_void_p()
    collection = ctypes.c_void_p()
    try:
        hresult = ole32.CoCreateInstance(
            ctypes.byref(_CLSID_MMDEVICE_ENUMERATOR),
            None,
            _CLSCTX_ALL,
            ctypes.byref(_IID_IMMDEVICE_ENUMERATOR),
            ctypes.byref(enumerator),
        )
        if hresult != 0 or not enumerator.value:
            return None
        pattern = str(output_device or "").strip().lower()
        if not pattern or pattern == "default":
            device = ctypes.c_void_p()
            hresult = _com_call(
                enumerator.value,
                4,
                ctypes.c_int32,
                (ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)),
                _E_RENDER,
                _E_CONSOLE,
                ctypes.byref(device),
            )
            if hresult != 0 or not device.value:
                return None
            try:
                return _read_device(device.value)[1]
            finally:
                _release(device.value)

        hresult = _com_call(
            enumerator.value,
            3,
            ctypes.c_int32,
            (ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)),
            _E_RENDER,
            _DEVICE_STATE_ACTIVE,
            ctypes.byref(collection),
        )
        if hresult != 0 or not collection.value:
            return None
        count = wintypes.UINT()
        hresult = _com_call(collection.value, 3, ctypes.c_int32, (ctypes.POINTER(wintypes.UINT),), ctypes.byref(count))
        if hresult != 0:
            return None
        endpoints: list[tuple[str, int | None]] = []
        for index in range(count.value):
            device = ctypes.c_void_p()
            hresult = _com_call(
                collection.value,
                4,
                ctypes.c_int32,
                (wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)),
                index,
                ctypes.byref(device),
            )
            if hresult != 0 or not device.value:
                continue
            try:
                name, form_factor = _read_device(device.value)
            finally:
                _release(device.value)
            if name:
                endpoints.append((name.lower(), form_factor))
        exact = [form for name, form in endpoints if name == pattern]
        matches = exact or [form for name, form in endpoints if pattern in name]
        if not matches or any(form is None for form in matches):
            return None
        # Multiple matching endpoints of different kinds are ambiguous: use the safe form.
        return matches[0] if len(set(matches)) == 1 else None
    finally:
        _release(collection.value)
        _release(enumerator.value)
        if uninitialise:
            ole32.CoUninitialize()
