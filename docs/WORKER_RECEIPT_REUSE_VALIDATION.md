# Rechecking evidence during a Bot handoff

The previous literal handoff left two Qwen submissions unfinished on the rail fixture. In one run the Bot reran the passed check twice. In the other it read the same register twice before the edit and reached the limit at the passing check. This comparison measures the new Worker guidance against that literal handoff. Both arms use the same automatic continuation when the Bot explicitly authorizes it.

## Experiment

Each arm uses the same two local MLX models, six original and six previously measured transfer fixtures, two lesson settings, two action menu orders and the same sandboxed release checker. Each matched pair starts from independent copies of the same ledger with isolated prompts. A requester can use eight operations, including waiting, checking and submission. A consulted peer has four separate operations. The acceptance criterion requires a correct saved file, a passed check on the submitted state and an actual submission. Conflicting and incomplete records also require a correct, inspected peer report and a cited resolution. The bridge uses real model logits to choose from named actions. Gantry carries the verified value and executes an authorized continuation. The parent prepared the experiment. The measured Bots chose their actions without recovery interventions.

The change gives the model the current read and check receipts and the remaining requester budget at the handoff. The choice bridge lets the Bot deliberately reopen a covered operation. Previously unobserved inputs and general engineering questions remain available. Multiple interface changes were measured together. These trials cannot attribute the improvement purely to displaying a receipt, changing the menu, or explaining the remaining budget.

## Measured results

| Final comparison at `87e036f` | Prior handoff submitted | Updated handoff submitted |
| --- | ---: | ---: |
| Original six fixtures | 45/48 | 47/48 |
| Six transfer fixtures | 47/48 | 47/48 |
| Total | 92/96 | 94/96 |

In **both** formerly failing rail variants the same baseline failed again. The updated requester consulted, waited, inspected, cited the answer, then elected to save, check and submit. Each used seven requester operations and two peer operations. No model call or executed operation was forgiven. Across all pairs, three gained acceptance, one lost acceptance, one failed both ways, and 91 passed both ways. The updated Bots submitted all 32 agreement tasks without a question and completed the correct consultation chain on all 64 tasks with gaps or disagreements. The saved ledgers contain a successful non-diagnostic check on the final state of every accepted task in both arms.

Repeated reads of the **register** on the same state fell from three to one. Reruns of an already passed release check fell from two to zero. Reading a peer report uses a different operation. One updated Llama trial on the cap fixture read the same peer response twice and exhausted the requester budget after a successful check. Another on the pawl fixture explicitly reopened the register and requested a pre-edit diagnostic. It saved the correct file on the last operation. Both are failures. Peer report inspection and purposeful audit remain useful when evidence changes. The absolute difference in total submissions is small. On the same baseline pawl variant, the greedy Llama bridge made a different choice on an identical serialized prompt across rounds. The cause of that difference is unverified.

At the preliminary freeze `4ea5c8f`, the original set improved from 46/48 to 48/48. In a complete repeat of the transfer set both arms submitted 47/48. The final implementation extends receipt guidance to the consultation menu after the preliminary cap failure. The transfer fixtures had been used previously. There were 192 trials per complete round. Retain both [anonymous complete-round tables](evidence/worker-receipt-reuse.csv).

An earlier Qwen transfer run stopped during its 16th trial with an expired or replaced runtime lease. Of 15 written results, nine prior and five updated trials passed. One updated task was held on a stale basis. The 16th result was never written. A sandboxed restart could not initialize Metal and started zero trials. Both attempts are reported separately from the complete paired cohorts. The subsequent runs used the local GPU and fresh directories. The results measure categorical file selection and submission under an action limit. They do not establish a reduction in elapsed engineering time.

## Changes during a check

A separate integration test issues a nonblocking peer update immediately after the first real check passes and checkpoints a new saved state after the second pass. The test changes one condition at a time while the candidate bytes stay identical. Core refuses the earlier submission at both boundaries. The Worker reads the source and runs the installed checker again, then completes the task on the third pass. The test driver deliberately injects those changes and selects the lookup and check. It is excluded from the model comparison. Unit tests cover changed source hashes, check definitions, task attempts, human guidance, reviewed answers, superseding failures and receipts without a recorded basis.

## Reproduction

Use the pinned local model snapshots and MLX environment from the [preceding study](WORKER_LITERAL_HANDOFF_VALIDATION.md). Choose new private output directories for every run.

```sh
export HF_HUB_OFFLINE=1
for cohort in regression transfer; do
  python examples/worker_consultation_trial.py --compare-reuse --handoff "$cohort" --model "$QWEN_MODEL" --output "$RESULTS/$cohort-qwen"
  python examples/worker_consultation_trial.py --compare-reuse --handoff "$cohort" --model "$LLAMA_MODEL" --output "$RESULTS/$cohort-llama"
  python examples/summarize_worker_consultation.py "$RESULTS/$cohort-qwen" "$RESULTS/$cohort-llama"
done
PYTHONPATH=tests python -m unittest test_crew_runtime.CrewRuntimeTests.test_reuse_rechecks_after_a_peer_update_and_a_new_checkpoint
```
