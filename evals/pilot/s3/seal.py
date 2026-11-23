"""Sealing for the S3 pilot's collection snapshot (ADR-0010).

The collection run (WS2) must commit FRA's extracted figures as evidence on the as-of date,
yet nobody may read them before the ground truth is frozen (D9). So the output is sealed:
encrypted with authenticated encryption, so it is unreadable without the key and any
change to a sealed file, or a wrong key, makes unsealing fail instead of returning
different data.

Design:
- `SealBackend` is the interface the collection script uses; it does not know which
  algorithm is behind it. The only implementation is `FernetBackend` (`fernet-v1`), the
  high-level recipe of the `cryptography` package (a development-only dependency).
- There is no fallback: if `cryptography` is missing, sealing refuses to run.
- The key lives in a file **outside** the repository. Every function that touches a key
  file refuses a path inside the repository, before reading or writing anything.
- Error messages are written here, never copied from the library, so they cannot carry
  sealed content.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Protocol, runtime_checkable

try:
    from cryptography.fernet import Fernet as _Fernet
    from cryptography.fernet import InvalidToken as _InvalidToken
except ImportError:  # pragma: no cover - exercised by monkeypatching _Fernet in the tests
    _Fernet = None
    _InvalidToken = None

PROJECT_ROOT = Path(__file__).resolve().parents[3]

FERNET_BACKEND_ID = "fernet-v1"


class SealError(Exception):
    """Sealing or unsealing refused or failed. The message never contains sealed data."""


@runtime_checkable
class SealBackend(Protocol):
    backend_id: str

    def seal(self, plaintext: bytes) -> bytes:
        """Encrypt and authenticate `plaintext`; return the sealed token."""
        ...

    def unseal(self, token: bytes) -> bytes:
        """Return the plaintext, or raise `SealError` (wrong key or modified token)."""
        ...


def _require_cryptography() -> None:
    if _Fernet is None:
        raise SealError("the 'cryptography' package is not installed; sealing refuses to run (no fallback cipher)")


class FernetBackend:
    """Fernet: AES-128-CBC with HMAC-SHA256 (encrypt-then-MAC), a versioned token format."""

    backend_id = FERNET_BACKEND_ID

    def __init__(self, key: bytes):
        _require_cryptography()
        try:
            self._fernet = _Fernet(key)
        except (ValueError, TypeError):
            raise SealError("the key file does not contain a valid Fernet key") from None

    def __repr__(self) -> str:  # never show the key
        return f"FernetBackend(backend_id={self.backend_id!r})"

    def seal(self, plaintext: bytes) -> bytes:
        return self._fernet.encrypt(plaintext)

    def unseal(self, token: bytes) -> bytes:
        try:
            return self._fernet.decrypt(token)
        except _InvalidToken:
            raise SealError("sealed data failed authentication: wrong key or modified file") from None


# --------------------------------------------------------------------------------------
# Key files
# --------------------------------------------------------------------------------------

def is_inside(path: str | Path, root: str | Path) -> bool:
    """True if `path` is `root` or anywhere below it (after resolving `..` and links)."""
    resolved = Path(path).resolve()
    root_resolved = Path(root).resolve()
    return resolved == root_resolved or root_resolved in resolved.parents


def check_key_path(path: str | Path, *, root: str | Path = PROJECT_ROOT) -> Path:
    if is_inside(path, root):
        raise SealError("refusing a key file inside the repository; keep the key outside it")
    return Path(path)


def generate_key() -> bytes:
    _require_cryptography()
    return _Fernet.generate_key()


def write_new_key(path: str | Path, *, root: str | Path = PROJECT_ROOT) -> Path:
    """Create a new key file. Refuses a path inside the repository or an existing file."""
    key_path = check_key_path(path, root=root)
    if key_path.exists():
        raise SealError("refusing to overwrite an existing key file")
    if not key_path.parent.is_dir():
        raise SealError("the folder for the key file does not exist")
    key = generate_key()
    with open(key_path, "xb") as handle:  # "x": fail if the file appeared meanwhile
        handle.write(key + b"\n")
    return key_path


def load_backend(path: str | Path, *, root: str | Path = PROJECT_ROOT) -> FernetBackend:
    """Read a key file (outside the repository) and return the sealing backend."""
    key_path = check_key_path(path, root=root)
    if not key_path.is_file():
        raise SealError("key file not found")
    return FernetBackend(key_path.read_bytes().strip())


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
