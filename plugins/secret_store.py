"""Cifrado transparente de secretos en reposo usando Windows DPAPI."""

import base64
import copy
import ctypes
import logging
import os
from ctypes import wintypes

PREFIX = "dpapi:v1:"
_ENTROPY = b"JAVIER-secret-store-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1

_logger = logging.getLogger("javier.secret_store")


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


_crypt32 = None
_kernel32 = None


def _init_dpapi():
    global _crypt32, _kernel32
    if _crypt32 is not None and _kernel32 is not None:
        return _crypt32, _kernel32

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL

    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL

    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    _crypt32 = crypt32
    _kernel32 = kernel32
    return _crypt32, _kernel32


def _make_blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array]:
    buf = (ctypes.c_char * len(data)).from_buffer_copy(data)
    blob = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def _dpapi_protect(data: bytes) -> bytes:
    crypt32, kernel32 = _init_dpapi()
    in_blob, in_buf = _make_blob(data)
    entropy_blob, entropy_buf = _make_blob(_ENTROPY)
    out_blob = _DATA_BLOB()

    try:
        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            err = ctypes.get_last_error()
            raise OSError(err, f"CryptProtectData falló (código {err})")
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        # Mantener referencias vivas hasta después de la llamada
        _ = (in_buf, entropy_buf)
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def _dpapi_unprotect(data: bytes) -> bytes:
    crypt32, kernel32 = _init_dpapi()
    in_blob, in_buf = _make_blob(data)
    entropy_blob, entropy_buf = _make_blob(_ENTROPY)
    out_blob = _DATA_BLOB()

    try:
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            err = ctypes.get_last_error()
            raise OSError(err, f"CryptUnprotectData falló (código {err})")
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        _ = (in_buf, entropy_buf)
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def disponible() -> bool:
    return os.name == "nt"


def es_cifrado(valor: str) -> bool:
    return isinstance(valor, str) and valor.startswith(PREFIX)


def cifrar(valor: str) -> str:
    if not isinstance(valor, str) or not valor:
        return ""
    if es_cifrado(valor):
        return valor
    if not disponible():
        return valor
    try:
        protected = _dpapi_protect(valor.encode("utf-8"))
        encoded = base64.b64encode(protected).decode("ascii")
        return f"{PREFIX}{encoded}"
    except Exception as exc:
        _logger.warning("No se pudo cifrar secreto con DPAPI (%s).", type(exc).__name__)
        return valor


def descifrar(valor: str) -> str:
    if not isinstance(valor, str) or not valor:
        return ""
    if not es_cifrado(valor):
        return valor
    if not disponible():
        _logger.warning("No se puede descifrar secreto DPAPI fuera de Windows.")
        return ""
    try:
        raw_b64 = valor[len(PREFIX):]
        protected = base64.b64decode(raw_b64.encode("ascii"), validate=True)
        plain = _dpapi_unprotect(protected)
        return plain.decode("utf-8")
    except Exception as exc:
        _logger.warning("No se pudo descifrar secreto con DPAPI (%s).", type(exc).__name__)
        return ""


def cifrar_config(cfg: dict) -> dict:
    if not isinstance(cfg, dict):
        return cfg
    out = copy.deepcopy(cfg)

    asst = out.get("asistente")
    if isinstance(asst, dict):
        api_key = asst.get("api_key")
        if isinstance(api_key, str) and api_key:
            asst["api_key"] = cifrar(api_key)
        api_keys = asst.get("api_keys")
        if isinstance(api_keys, dict):
            for prov, val in list(api_keys.items()):
                if isinstance(val, str) and val:
                    api_keys[prov] = cifrar(val)

    tunel = out.get("tunel")
    if isinstance(tunel, dict):
        token = tunel.get("token")
        if isinstance(token, str) and token:
            tunel["token"] = cifrar(token)

    return out


def descifrar_config(cfg: dict) -> tuple[dict, bool]:
    if not isinstance(cfg, dict):
        return cfg, False
    out = copy.deepcopy(cfg)
    hay_texto_plano = False
    dpapi_ok = disponible()

    def _procesar(val: str) -> str:
        nonlocal hay_texto_plano
        if dpapi_ok and not es_cifrado(val):
            hay_texto_plano = True
        return descifrar(val)

    asst = out.get("asistente")
    if isinstance(asst, dict):
        api_key = asst.get("api_key")
        if isinstance(api_key, str) and api_key:
            asst["api_key"] = _procesar(api_key)
        api_keys = asst.get("api_keys")
        if isinstance(api_keys, dict):
            for prov, val in list(api_keys.items()):
                if isinstance(val, str) and val:
                    api_keys[prov] = _procesar(val)

    tunel = out.get("tunel")
    if isinstance(tunel, dict):
        token = tunel.get("token")
        if isinstance(token, str) and token:
            tunel["token"] = _procesar(token)

    return out, hay_texto_plano
