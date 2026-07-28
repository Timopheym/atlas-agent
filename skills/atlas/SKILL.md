---
name: atlas
description: Connect to and operate short-lived sessions in a hosted Progress Atlas environment through the installed `atlas` JSON CLI. Use when a user supplies an Atlas invitation URL, asks an agent to navigate or filter a live Atlas Landscape, or wants to verify that their Atlas CLI and agent skill are installed and connected.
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
