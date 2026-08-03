---
name: atlas
description: Connect to hosted Progress Atlas through the installed JSON CLI. Use for live Landscape invitations, durable Research invitations, evidence-bound Atlas questions, or CLI and skill connection checks.
---

# Atlas

Use the `atlas` CLI as the only transport to hosted Atlas. Treat every command as JSON in and JSON
out. Never repeat invitation URLs, URL fragments, bearer credentials, or local credential-store
contents in a response.

## Verify setup

When the user supplies an Atlas connection-check URL, pass it through stdin and report the CLI and
skill status without exposing the URL:

```sh
atlas connect test -
```

Run `atlas doctor` for a local-only diagnosis. If it reports `skill_missing`, ask the user to
install this skill with the command shown on their Atlas setup page, then restart or reload their
agent harness.

## Join a Landscape session

1. Pass a new invitation to `atlas landscape attach -` through stdin. Do not save it elsewhere.
2. Run `atlas landscape describe` and `atlas landscape state` before changing the view.
3. Resolve user-facing names with `atlas landscape targets --kind <kind> --query <text>`. Never
   guess entity IDs.
4. Apply the smallest patch that satisfies the request:

   ```sh
   atlas landscape apply '{"mode":"flat","emphasis":"evidence"}'
   ```

5. If the CLI returns `revision_conflict`, read state again and retry only when the request still
   applies.
6. Report the resulting revision and visible change.

Use `atlas landscape watch` only when the user asks to follow browser changes continuously. Run
`atlas landscape detach` only when the user asks to disconnect or end the agent's participation.

Landscape commands control presentation state only. Never use them to edit findings, evidence,
ontology, sources, or other persistent Atlas data.

## Join a durable Research session

1. Pass the invitation JSON through stdin. Never echo or save the invitation itself:

   ```sh
   atlas research attach -
   ```

2. Read shared state with `atlas research show` before asking a question.
3. Ask through stdin when the question contains private or shell-sensitive text:

   ```sh
   atlas research ask -
   ```

   The default waits for the durable job. Use `--no-wait`, then
   `atlas research status --job <job-id>`, only when work should continue asynchronously.
4. Inspect the immutable retrieval record with `atlas research evidence [--job <job-id>]`.
   Resolve a cited source with `atlas research asset <artifact-id>`; do not fetch a different
   public copy and present it as the admitted Atlas version.
5. Use `atlas research detach` only when the user asks to revoke this agent's session capability.

Research answers are evidence-bound. Preserve each statement's `epistemicClass`, citations, and
coverage limits when reporting results. A `no_matches` or `discovery_required` result is not
evidence that a proposition is false. Fresh discovery cannot support an answer until Atlas admits
it to a sealed publication.
