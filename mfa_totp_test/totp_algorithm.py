"""TOTP/HOTP (RFC 4226 / RFC 6238) — somente stdlib."""

from __future__ import annotations

import base64
import hashlib
import hmac
import struct
from typing import Callable

DigestFactory = Callable[[], "hashlib._Hash"]


def hotp(
    secret: bytes,
    counter: int,
    digits: int = 6,
    digest: DigestFactory = hashlib.sha1,
) -> str:
    msg = struct.pack(">Q", counter)
    mac = hmac.new(secret, msg, digest).digest()
    offset = mac[-1] & 0x0F
    truncated = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(truncated % (10**digits)).zfill(digits)


def totp_at(
    secret: bytes,
    unix_time: int,
    period: int = 30,
    digits: int = 6,
    digest: DigestFactory = hashlib.sha1,
) -> str:
    if period <= 0:
        raise ValueError("period deve ser positivo")
    return hotp(secret, unix_time // period, digits=digits, digest=digest)


def seconds_remaining(unix_time: int, period: int = 30) -> int:
    rem = period - (unix_time % period)
    return rem if rem != 0 else period


def decode_base32_secret(raw: str) -> bytes:
    """Decodifica chave Base32 (espaços/hífens ignorados). Levanta ValueError se inválida."""
    cleaned = "".join(raw.split()).replace("-", "").upper()
    if not cleaned:
        raise ValueError("vazio")
    pad = (-len(cleaned)) % 8
    cleaned += "=" * pad
    try:
        return base64.b32decode(cleaned, casefold=True)
    except Exception:
        raise ValueError("base32 inválido") from None
