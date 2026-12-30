"""Signs with Ed25519, and checks such signatures. The key is 32 random bytes, written as base64."""

import binascii
from base64 import b64decode, b64encode, urlsafe_b64encode
from hashlib import sha256

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from ..application.ports import Signature


class InvalidKey(ValueError):
    pass


def _key_bytes(text: str) -> bytes:
    try:
        raw = b64decode(text, validate=True)
    except binascii.Error:
        raw = b""
    if len(raw) != 32:
        # The key itself never goes into a message.
        raise InvalidKey("A key is 32 bytes, written as base64.")
    return raw


def key_id(public: bytes) -> str:
    return sha256(public).hexdigest()[:16]


class Ed25519Signer:
    def __init__(self, private_key: str):
        self._key = Ed25519PrivateKey.from_private_bytes(_key_bytes(private_key))
        self._public = self._key.public_key().public_bytes_raw()

    @staticmethod
    def new_key() -> str:
        return b64encode(Ed25519PrivateKey.generate().private_bytes_raw()).decode()

    @property
    def public_key(self) -> str:
        return b64encode(self._public).decode()

    @property
    def key_id(self) -> str:
        return key_id(self._public)

    @property
    def jwk(self) -> dict[str, str]:
        """The public key in the form that browsers can import."""
        x = urlsafe_b64encode(self._public).rstrip(b"=").decode()
        return {"kty": "OKP", "crv": "Ed25519", "x": x, "kid": self.key_id, "alg": "EdDSA", "use": "sig"}

    def sign(self, message: bytes) -> Signature:
        return Signature(self.key_id, self._key.sign(message))


class Ed25519Checker:
    def __init__(self, public_key: str):
        self._public = _key_bytes(public_key)

    def accepts(self, message: bytes, signature: bytes) -> bool:
        try:
            Ed25519PublicKey.from_public_bytes(self._public).verify(signature, message)
        except InvalidSignature:
            return False
        return True


class Ed25519Checkers:
    def for_key(self, public_key: str) -> Ed25519Checker:
        """Raises InvalidKey."""
        return Ed25519Checker(public_key)
