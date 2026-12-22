# Production evidence and two API surfaces

Local implementation plan, 2026-12-22. Build on 817a187 (includes the local incident and Runner measurement work). Preserve existing worktrees. A customer runs existing tools. Gantry records observations and offers scoped actions. Agents choose what to investigate.

Workflow reference pinned for this task: addyosmani/agent-skills 6d9652ef3c1d10676d2bd61284e66c86cd3c6b41 at ~/.codex/references/addyosmani-agent-skills/revisions/6d9652ef3c1d10676d2bd61284e66c86cd3c6b41. Used using-agent-skills, specification, planning, API design, git workflow, incremental implementation, TDD, security, code review and documentation. Follow the task-specific refresh rule in preference to the older example pin.

## Decisions and boundaries

- One event ledger. Preserve raw, authenticated observations and a rebuildable per-serial projection. Scope identity by workspace, project, serial and source. Keep installed versions separate from the intended design. Reject late writes and mismatched retries. A retry never increments production counts.
- Keep the existing proposal, delegated execution, evaluation, Crew and Studio paths. A failed check creates a pinned incoming report. A human can attach a working baseline to it. A Bot can propose a hypothesis, request reinspection and propose a process change. A different trust boundary supplies measurements. Only a human can confirm a lesson or report an externally applied improvement with regression evidence. No automatic dispatch to hardware, deployment, shipping approval, model provider, or external account.
- Expose two bounded HTTP and SDK surfaces. Engineering is for direct development and diagnosis. Platform is for embedding existing and custom workflows, participation, evidence sources, cursor-based delivery and recovery. Both preserve service contracts, zone access, delegation, idempotency and MCP/CLI access. A URL prefix grants no authority.
- Do not infer manufacturing causality from a matching symptom. Show eligibility, exceptions, differences and missing data. Explicit reports may be inaccurate. Access review, equipment validation and plant qualification belong to the operator.

## Threat model and recovery

Untrusted adapter fields, files and model outputs cross the API boundary. Protect authorization, evidence integrity, customer IP and workload availability. Test spoofed stations, wrong projects, wrong units, replay with mutated input, stale versions, reordered events, malicious text and absence of evidence. Limit identifiers, text, lists and reads. Never run uploaded commands. Reject missing coverage. Do not let an agent approve its own conclusion. Enforce subscription scope on raw commands as well as HTTP. Keep anonymous fixtures only. Test ledger replay and recovery after restart. Back up before adoption. Existing workspaces need no rewrite. Disable the monitoring connection to stop new intake. For rollback after writes, keep a compatible reader or restore the pre-upgrade backup separately and retain the new ledger.

## Verification

Also applied the pinned frontend UI, accessibility, browser testing and debugging skills to the Studio slice. Keep public source and anonymous fixtures separate from local verification output.

Tests before implementation for each slice in todo.md. Use Python 3.12 unittest, local loopback HTTP, stdio MCP, temporary ledgers, the repository JS tests, security checks and a packaged build. Regenerate docs/api-contracts.json from Service. Check diffs and working tree. Record what was exercised separately from untested physical and model behavior. No release or remote changes.
