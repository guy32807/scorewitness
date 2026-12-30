"""Evidence about an enclave: from Google's Confidential Space, and from plain software for practice.

Confidential Space runs one container on a machine with encrypted memory. Its launcher hands out tokens, signed by
Google, that name the digest of that container. We put our binding into the token, so it also vouches for our keys.
https://cloud.google.com/confidential-computing/confidential-space/docs/reference/token-claims
"""

import json
from base64 import urlsafe_b64decode, urlsafe_b64encode
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import jwt

from ..application.sealed_receipt import EvidenceReader, InvalidEvidence
from ..domain.sealed import Evidence

AUDIENCE = "scorewitness"
ISSUER = "https://confidentialcomputing.googleapis.com"
GOOGLE_KEYS = (
    "https://www.googleapis.com/service_accounts/v1/metadata/jwk/signer@confidentialspace-sign.iam.gserviceaccount.com"
)
LAUNCHER = "/run/container_launcher/teeserver.sock"
_SOFTWARE = "software."


class ConfidentialSpaceAttestor:
    """Works only inside Confidential Space, where the launcher listens on a socket."""

    def __init__(self, socket: str = LAUNCHER, transport: httpx.AsyncBaseTransport | None = None):
        self._transport = transport or httpx.AsyncHTTPTransport(uds=socket)

    async def evidence(self, binding: str) -> str:
        request = {"audience": AUDIENCE, "token_type": "OIDC", "nonces": [binding]}
        async with httpx.AsyncClient(transport=self._transport, base_url="http://launcher", timeout=30) as client:
            reply = await client.post("/v1/token", json=request)
            reply.raise_for_status()
            return reply.text.strip()


class ConfidentialSpaceReader:
    """`keys` are Google's public keys for these tokens, as a JSON Web Key Set from GOOGLE_KEYS."""

    def __init__(self, keys: Mapping[str, Any]):
        self._keys = {key.key_id: key for key in jwt.PyJWKSet.from_dict(dict(keys)).keys}

    def read(self, evidence: str, at: datetime) -> Evidence:
        try:
            key = self._keys[jwt.get_unverified_header(evidence)["kid"]]
            claims = jwt.decode(
                evidence,
                key,
                algorithms=["RS256"],
                audience=AUDIENCE,
                issuer=ISSUER,
                options={"verify_exp": False, "verify_iat": False, "verify_nbf": False, "require": ["exp", "iat"]},
            )
            issued, expires = (datetime.fromtimestamp(claims[name], UTC) for name in ("iat", "exp"))
        except (jwt.PyJWTError, KeyError, TypeError, ValueError):
            raise InvalidEvidence("Google didn't sign this evidence, or its key isn't known any more.") from None
        # A receipt is read long after the token has expired. What counts is that it was valid during the run.
        if not issued - timedelta(minutes=1) <= at <= expires:
            raise InvalidEvidence("The evidence wasn't valid when the run ended.")
        nonces = claims.get("eat_nonce", [])
        container = claims.get("submods", {}).get("container", {})
        return Evidence(
            platform=f"Confidential Space, {claims.get('hwmodel', 'unknown')}",
            hardware=claims.get("swname") == "CONFIDENTIAL_SPACE" and claims.get("secboot") is True,
            debug=claims.get("dbgstat") != "disabled-since-boot",
            workload=str(container.get("image_digest", "")),
            binding=nonces if isinstance(nonces, str) else str(next(iter(nonces), "")),
        )


class SoftwareAttestor:
    """For practice and tests. It says about itself that it proves nothing, and readers refuse it unless told not to."""

    def __init__(self, workload: str):
        self._workload = workload

    async def evidence(self, binding: str) -> str:
        content = json.dumps({"workload": self._workload, "binding": binding})
        return _SOFTWARE + urlsafe_b64encode(content.encode()).decode()


class SoftwareReader:
    def read(self, evidence: str, at: datetime) -> Evidence:
        try:
            content = json.loads(urlsafe_b64decode(evidence.removeprefix(_SOFTWARE)))
            return Evidence("software", False, False, str(content["workload"]), str(content["binding"]))
        except (ValueError, KeyError, TypeError):
            raise InvalidEvidence("The evidence can't be read.") from None


class AnyEvidence:
    """Picks the reader by the form of the evidence. Google's keys are fetched only when they're needed."""

    def __init__(self, keys: Mapping[str, Any] | None = None, fetch: Sequence[str] = (GOOGLE_KEYS,)):
        self._keys, self._fetch = keys, fetch

    def _reader(self, evidence: str) -> EvidenceReader:
        if evidence.startswith(_SOFTWARE):
            return SoftwareReader()
        if self._keys is None:
            try:
                self._keys = cast("Mapping[str, Any]", httpx.get(self._fetch[0], timeout=15).raise_for_status().json())
            except (httpx.HTTPError, ValueError):
                raise InvalidEvidence("Google's keys can't be fetched, so the evidence can't be checked now.") from None
        return ConfidentialSpaceReader(self._keys)

    def read(self, evidence: str, at: datetime) -> Evidence:
        return self._reader(evidence).read(evidence, at)
