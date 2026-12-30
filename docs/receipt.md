# The receipt

<a id="v1"></a>

A receipt is a [DSSE](https://github.com/secure-systems-lab/dsse) envelope around an
[in-toto Statement v1](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md). Both are open standards
that supply-chain tools use, so we didn't invent a format for signatures.

## Fields of the predicate

| Field | Meaning |
| --- | --- |
| `verdict` | `confirmed`, `contradicted` or `not_checkable` |
| `method` | `replay` (recorded answers) or `fresh` (models asked again) |
| `witnessedAt` | when the witness did it, in UTC |
| `recipe` | the line of url4 |
| `benchmark` | its name, and a SHA-256 over all questions and right answers |
| `claimed` | score and compute as claimed |
| `found` | score, 95% interval, number of cases, compute, and a SHA-256 over all answers used. `null` when nothing could be run |
| `findings` | what is wrong, each with a fixed name, a sentence, and the cases where it shows |

The subject of the statement is the claim, named by its SHA-256 over canonical JSON (sorted keys, no spaces, UTF-8).

## Checking one

    scorewitness check my.receipt.json --key <public key as base64>

The public key of a server is at `/.well-known/scorewitness-keys.json`, as a JSON Web Key. The web page can check a
receipt in the browser, too.

By hand: the signature is Ed25519 over these bytes, with single spaces between the parts:

    DSSEv1 <length of payloadType> <payloadType> <length of payload> <payload>

## What it proves

That the holder of the key examined this claim, with this method, and found this. A key from the same website as the
receipt only proves that both come from there. If that isn't enough, get the key another way, or replay the claim yourself.
