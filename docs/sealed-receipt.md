# The receipt of a double-blind run

<a id="v1"></a>

It's a [DSSE](https://github.com/secure-systems-lab/dsse) envelope with an in-toto statement, like
[the other receipt](receipt.md). But no published key is needed to check it, because it carries its own evidence.

| Field of the predicate | Meaning |
| --- | --- |
| `terms` | what both sides signed: public keys, salted commitments, digest of the program, instruction, release rule |
| `approvals` | their Ed25519 signatures over `scorewitness/approve/v1 ` and the SHA-256 of the terms |
| `released` | the result that the release rule let out: total, 95% interval, large enough families, and how many are hidden |
| `execution` | start and end, the enclave's two public keys, the nonce, and the evidence of the platform |

A commitment is `SHA-256(salt + SHA-256(content))` with 32 secret random bytes as salt.

## Checking one

    scorewitness sealed check receipt.json --workload sha256:<digest of the image that you checked>

It follows a chain, and shows every link:

1. **evidence**: Google signed the token, and it was valid when the run ended.
2. **hardware**, **debug**: a Confidential Space machine with secure boot, and nobody could log in.
3. **workload**: the program is the one in the terms, and the one you expect.
4. **keys**: the evidence names the key that signed this receipt.
5. **signature**: the content is unchanged.
6. **approvals**: both sides agreed to exactly these terms.

`--allow-software` accepts a practice run without protected hardware. Such evidence proves nothing, since anybody can
write it. The [example](https://scorewitness.vercel.app/#/double-blind) lets you try that.

## With PySyft

A [PySyft enclave](https://github.com/OpenMined/PySyft/tree/dev/packages/syft-enclave) signs its own receipts, and a job
can add its results to them. Run this as the last step of the job:

    scorewitness verify my-claim.json --syft-claims outputs/receipt_claims.json

The file has the four keys that such a job may set. It's written from PySyft's source, and hasn't been tried inside a
running PySyft enclave yet.
