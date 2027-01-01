# -*- coding: utf-8 -*-
"""Windows DPAPI 口令保护：配置 JSON 里 password 字段密文落盘。

当前用户范围（CryptProtectData 不带 CRYPTPROTECT_LOCAL_MACHINE）：
  · 同一台机器、同一个 Windows 用户才能解开 —— 配置拷到别的机器/用户后口令失效，
    加载时返回空串，让用户重新输入，而不是把密文当口令发给服务器；
  · 非 Windows 或 DPAPI 调用失败时回退明文（不让保存配置失败）；
  · 已加密的值带 `dpapi1:` 前缀，重复加密是幂等的。
"""
import base64
import copy
import ctypes
from ctypes import wintypes

PREFIX = "dpapi1:"
_ENTROPY = b"transfer-files-v1"       # 固定附加熵，避免同明文在不同产品间互换


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob_from_bytes(data):
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def _dpapi(data, protect):
    if not data:
        return b""
    if not hasattr(ctypes, "windll"):
        raise OSError("DPAPI 仅 Windows 可用")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(_DataBlob), ctypes.c_void_p,
                   ctypes.POINTER(_DataBlob), ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob)]
    fn.restype = wintypes.BOOL
    in_blob, _keep_in = _blob_from_bytes(data)
    ent_blob, _keep_ent = _blob_from_bytes(_ENTROPY)
    out_blob = _DataBlob()
    ok = fn(ctypes.byref(in_blob), None, ctypes.byref(ent_blob), None, None,
            0x01, ctypes.byref(out_blob))          # CRYPTPROTECT_UI_FORBIDDEN
    if not ok:
        raise OSError("DPAPI 调用失败（错误码 %s）" % ctypes.get_last_error())
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def is_protected(value):
    return isinstance(value, str) and value.startswith(PREFIX)


def protect(text):
    """明文 → `dpapi1:<base64>`；空/已加密/失败时原样返回。"""
    if not isinstance(text, str) or not text or text.startswith(PREFIX):
        return text
    try:
        raw = _dpapi(text.encode("utf-8"), True)
    except Exception:                                  # noqa: BLE001
        return text
    return PREFIX + base64.b64encode(raw).decode("ascii")


def unprotect(text):
    """`dpapi1:<base64>` → 明文；明文原样返回；解不开返回空串（需用户重填）。"""
    if not isinstance(text, str) or not text.startswith(PREFIX):
        return text
    try:
        raw = base64.b64decode(text[len(PREFIX):].encode("ascii"))
        return _dpapi(raw, False).decode("utf-8")
    except Exception:                                  # noqa: BLE001
        return ""


def _walk(obj, fn, encrypt):
    """深拷贝并把 dict 里 password 字段过 fn。"""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "password" and isinstance(v, str):
                out[k] = fn(v) if v else v
            else:
                out[k] = _walk(v, fn, encrypt)
        return out
    if isinstance(obj, list):
        return [_walk(x, fn, encrypt) for x in obj]
    return copy.deepcopy(obj)


def encrypt_tree(obj):
    """把树里所有非空 password 明文加密（已加密的不动）。"""
    return _walk(obj, protect, True)


def decrypt_tree(obj):
    """把树里所有 `dpapi1:` 口令解密；明文原样。"""
    return _walk(obj, unprotect, False)


def has_plaintext_password(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "password" and isinstance(v, str) and v and not v.startswith(PREFIX):
                return True
            if has_plaintext_password(v):
                return True
        return False
    if isinstance(obj, list):
        return any(has_plaintext_password(x) for x in obj)
    return False
