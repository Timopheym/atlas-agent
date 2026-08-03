# Atlas Agent

Portable, open-source CLI and [Agent Skill](https://agentskills.io/) for connecting any supported
AI coding harness to a hosted [Progress Atlas](https://github.com/Timopheym/atlas) environment.

## Install

Install the CLI directly from GitHub with `uv`:

```sh
uv tool install git+https://github.com/Timopheym/atlas-agent.git
```

Install the portable skill globally for every locally detected harness:

```sh
npx skills add Timopheym/atlas-agent --skill atlas --global --yes
```

Choose one harness explicitly when preferred:

```sh
npx skills add Timopheym/atlas-agent --skill atlas --global --agent codex --yes
npx skills add Timopheym/atlas-agent --skill atlas --global --agent claude-code --yes
```

Other CLI installation methods:

```sh
pipx install git+https://github.com/Timopheym/atlas-agent.git
pip install --user git+https://github.com/Timopheym/atlas-agent.git
```

Run `atlas doctor` to inspect the CLI and skill locally. The Atlas platform's `/agents` page creates
a short-lived connection check that verifies the real hosted route as well.

## Use

Ask the agent to connect using the one-time invitation copied from an Atlas Landscape. The skill
will use:

```sh
atlas landscape attach -
atlas landscape describe
atlas landscape state
atlas landscape targets --kind parcel --query manipulation
atlas landscape apply '{"mode":"flat","parcelId":"parcel-id"}'
```

The CLI emits one JSON object per command. Invitations and attached credentials are never printed.
Credentials are stored with mode `0600` under `ATLAS_STATE_DIR`, or under the platform user-state
directory by default. Plain HTTP is accepted only for loopback development environments.

Atlas Research sessions are durable and shared with the web workspace. Copy the invitation JSON
from **Open in agent**, then use the same cited answer/evidence record from the CLI:

```sh
atlas research attach -
atlas research show
atlas research ask 'What evidence supports this comparison?'
atlas research evidence
atlas research asset 0123456789abcdef
atlas research detach
```

`research ask` waits for the durable job by default. `--no-wait` returns its job id for later use
with `atlas research status --job <job-id>`. Capability credentials are scoped to one session and
stored separately from short-lived Landscape credentials.

## Development

```sh
uv sync
uv run pytest -q
uv build
```

## License

MIT
