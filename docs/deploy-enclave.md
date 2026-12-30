# Run an enclave

For the person who runs a double-blind evaluation at a partner's site. [Design and limits](adr/0006-double-blind.md)
come first: read them before you use real secrets.

## 1. Practice on one computer

Needs Docker, and a model as a GGUF file. There is no protected hardware here, and the receipt says so.

    docker compose -f deploy/compose.yaml up --build --detach --wait
    uv run python scripts/practice_run.py model.gguf http://127.0.0.1:8080 receipt.json

The script plays both sides. These are the same steps by hand, each side on its own computer:

| Step | Who | Command |
| --- | --- | --- |
| Make a key pair | each side | `scorewitness new-key`. Keep the private half in a file |
| Make a commitment | each side | `scorewitness sealed prepare evaluator questions.json` or `… prepare model_owner model.gguf` |
| Write the terms | either side | `scorewitness sealed terms --title … --evaluator … --model-owner … --benchmark … --model … --workload …` |
| Read and join | each side | `scorewitness sealed join <role> <file> --terms terms.json --key my.key --enclave <address>` |
| Get the result | each side | `scorewitness sealed wait --terms terms.json --enclave <address> --receipt receipt.json` |
| Check it | anybody | `scorewitness sealed check receipt.json --workload sha256:…` |

`prepare` writes a salt next to the file. Keep it as secret as the file itself.

The questions are JSON: `id`, `title` and `cases`, each with `id`, `family`, `question` and `expected`.

## 2. With protected hardware, on Google Cloud

**This part hasn't been run yet.** `terraform validate` accepts it, and the tests check evidence in Google's documented
form, signed with a test key. Plan time for the first real start.

1. Build the image, push it to a registry, and note its digest. Both sides look at this image, and put the digest into
   the terms.
2. Start the machine:

       cd deploy/terraform
       terraform init
       terraform apply -var project=… -var image=registry/name@sha256:… -var 'clients=["203.0.113.7/32"]'

3. Both sides join without `--allow-software`. If any check fails, nothing is sent.
4. `terraform destroy` when the receipts are saved. The keys disappear with the machine.

The opened model lies in memory, and the runtime needs more on top, so give the machine about three times its size.

## 3. On a partner's Kubernetes

    kubectl apply -k deploy/kubernetes
    kubectl -n scorewitness port-forward service/enclave 8080:80

Set the registry and the digest in `kustomization.yaml` first. The pod runs as a normal user, with a read-only disk, no
rights and no way out to the network. Ordinary nodes give no protection from whoever runs the cluster, so this is for
practice, or for a partner whom both sides trust.

## When something is wrong

| What you see | Likely reason | What to do |
| --- | --- | --- |
| `FAILED workload` | another image runs than the terms name | compare the digests. Don't sign new terms just to make it pass |
| `FAILED debug` | somebody started the debug image | use the family `confidential-space` |
| `unreadable part` | the enclave restarted, or the part was changed on its way | both sides join again |
| `other model`, `other benchmark` | the part isn't the one in the terms | run `prepare` again, and compare |
| `model failed` | no GGUF file, too little memory, or an unknown architecture | try the file with llama.cpp outside |
| 409 "no room for another run" | 16 runs since the start | save the receipts, and restart |
| 404 after it worked before | it restarted, and all runs are gone | both sides join again |

Logs hold paths, states and times, and never a question, an answer or a cause of failure in words. That makes problems
harder to find, on purpose.
