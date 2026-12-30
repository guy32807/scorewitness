# 6. Double-blind runs in an enclave

Status: accepted

## Context

The other claims here rest on a public benchmark, so a model could have learned it. Private questions solve that, but
then somebody has to run the model on them. If the evaluator does, they get the weights. If the model owner does, they
get the questions.

## Decision

Both sides send their part to one program, the enclave, on hardware that keeps its memory encrypted.

1. Each side hides its part behind a **salted commitment**. A plain hash isn't enough: whoever can guess the questions
   could confirm the guess.
2. Both sign the same **terms**: the two commitments, the digest of the program, the instruction, and what may come out.
3. Each side asks the enclave for **evidence** with a fresh nonce. The platform signs which program runs, and the enclave
   puts its own keys into that. Nothing private is sent before every check has passed.
4. Each part is **encrypted for that enclave and those terms** (HPKE with ML-KEM-768 and X25519, then AES-256-GCM in
   chunks). The keys exist only in the memory of the process.
5. The enclave runs once, applies the **release rule**, deletes both parts and signs a receipt that carries the evidence.

The release rule hides small families of questions, and also the next one when the total would give a small one away.

The rules and the order of the steps are in the core, without I/O. The enclave's server, the encryption, the platform and
the model runtime are adapters. So every rule is tested without an enclave.

## What this protects against

| Who | tries | what stops it |
| --- | --- | --- |
| Operator | to read the parts | they are encrypted for the enclave, and its memory is encrypted by hardware |
| Operator | to start other code, or a debug machine | the evidence says so, and both sides check it before sending |
| Operator | to change settings from outside | the image allows one setting: the size limit for models |
| Anybody | to swap the enclave's keys on the way | the keys are bound into the evidence |
| Either side | to send another part than agreed | the enclave compares the commitment |
| Either side | to read the other's part in an error or a log | errors have fixed names, and the runtime's output is thrown away |

## What it doesn't protect against

- **A score tells a little.** Many runs with slightly different questions tell a lot. The enclave refuses the same terms
  twice, but it forgets them at a restart, and new terms are new. Each side has to count what it signs.
- **A model can pass on a little, too.** A model made for this could get answers right or wrong in a pattern. It can only
  say as much as the released numbers hold. Turn off the families to make that less.
- **A hostile model file.** llama.cpp reads it in C++, in the same container as the questions. A bug there could break the
  wall between the two. Separate enclaves for each would be the next step.
- **The hardware and Google.** Somebody has to be trusted to say what runs. Here it's AMD's chip and Google's signature.
- **What the operator sees anyway:** sizes, times, the terms and the receipt. Put TLS in front if the network shouldn't.
- **Whether customers get this model.** The receipt names one file.

## Consequences

- A restart loses all runs, because the keys are gone. That's the price for never writing a key down.
- There is one replica, and one run at a time.
- The image isn't reproducible bit for bit. So both sides must look at the same image, and not only at the same source.
- Google replaces its signing keys. A receipt that has to last should be kept together with the keys of that day.
