"""Signs one receipt with a key that is thrown away, so the web tests can check what Python wrote."""

import asyncio
import json
from pathlib import Path

from scorewitness.adapters.ed25519 import Ed25519Signer
from scorewitness.application.receipt import receipt
from scorewitness.bootstrap import Settings, build

OUT = Path(__file__).parents[1] / "web/tests/receipt.json"


async def main() -> None:
    services = build(Settings(signing_key=None))
    signer = Ed25519Signer(Ed25519Signer.new_key())
    seen = await services.replay(services.by_id["llama3.2-alone"])
    OUT.write_text(json.dumps({"receipt": receipt(seen, signer), "keys": [signer.jwk]}, indent=1) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
