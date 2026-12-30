"""Encrypts a part so that only one enclave can open it, and only under the agreed terms.

A fresh key encrypts the content in chunks, so a model with many gigabytes never has to fit into memory. HPKE (RFC
9180) encrypts that key for the enclave. The key exchange combines ML-KEM with X25519, because the weights of a model
can still be worth stealing when today's traffic can be broken.

The file: 4 bytes length of the encrypted key, the encrypted key, then chunks of AES-256-GCM. The nonce of a chunk holds
its number and whether it's the last one, so chunks can't be moved, left out or cut off (the STREAM construction).
"""

import struct
from base64 import b64decode, b64encode
from collections.abc import Iterator
from itertools import count
from secrets import token_bytes
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import mlkem, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hpke import (
    AEAD,
    KDF,
    KEM,
    MLKEM768X25519PrivateKey,
    MLKEM768X25519PublicKey,
    Suite,
)

from ..application.sealed_run import CannotOpen

CHUNK = 1024 * 1024
_TAG = 16
_MLKEM_KEY = 1184
_SUITE = Suite(KEM.MLKEM768_X25519, KDF.HKDF_SHA256, AEAD.AES_256_GCM)


class Readable(Protocol):
    def read(self, size: int, /) -> bytes: ...


def _nonce(number: int, last: bool) -> bytes:
    return struct.pack(">QxxxB", number, last)


def _blocks(source: Readable, size: int) -> Iterator[tuple[bytes, bool]]:
    """Each block with whether it's the last one. An empty source has one empty block."""
    block = source.read(size)
    while True:
        following = source.read(size) if len(block) == size else b""
        yield block, not following
        if not following:
            return
        block = following


def seal(source: Readable, public_key: str, context: bytes) -> Iterator[bytes]:
    """Raises ValueError for a key that can't be read."""
    raw = b64decode(public_key, validate=True)
    key = MLKEM768X25519PublicKey(
        mlkem.MLKEM768PublicKey.from_public_bytes(raw[:_MLKEM_KEY]),
        x25519.X25519PublicKey.from_public_bytes(raw[_MLKEM_KEY:]),
    )
    content_key = token_bytes(32)
    wrapped = _SUITE.encrypt(content_key, key, context)
    yield struct.pack(">I", len(wrapped)) + wrapped
    cipher = AESGCM(content_key)
    for number, (block, last) in enumerate(_blocks(source, CHUNK)):
        yield cipher.encrypt(_nonce(number, last), block, context)


class SealingKey:
    """The private half stays in the memory of this process."""

    def __init__(self) -> None:
        self._mlkem = mlkem.MLKEM768PrivateKey.generate()
        self._x25519 = x25519.X25519PrivateKey.generate()

    @property
    def public_key(self) -> str:
        raw = self._mlkem.public_key().public_bytes_raw() + self._x25519.public_key().public_bytes_raw()
        return b64encode(raw).decode()

    def open(self, sealed: Readable, context: bytes) -> Iterator[bytes]:
        """Raises CannotOpen, possibly after some blocks. Use the content only when the iterator has ended."""
        try:
            (length,) = struct.unpack(">I", sealed.read(4))
            if length > 4096:
                raise CannotOpen
            key = MLKEM768X25519PrivateKey(self._mlkem, self._x25519)
            cipher = AESGCM(_SUITE.decrypt(sealed.read(length), key, context))
            numbers = count()
            for block, last in _blocks(sealed, CHUNK + _TAG):
                yield cipher.decrypt(_nonce(next(numbers), last), block, context)
        except (InvalidTag, struct.error, ValueError):
            raise CannotOpen from None
