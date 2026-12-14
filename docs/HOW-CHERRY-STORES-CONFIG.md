# How Cherry Studio stores its settings (research notes, Cherry Studio 2.2.8, Windows)

Checked on 12 Dec 2026 by reading Cherry Studio 2.2.8's own code (`resources\app.asar`) and its database
schema. Later versions may differ: `install.ps1` checks the schema first; if it changed, it writes nothing
and uses the official import links below instead.

## Where things live

| What | Where |
|---|---|
| App | `%LOCALAPPDATA%\Programs\Cherry Studio\Cherry Studio.exe` |
| All settings, providers, keys, models, assistants, agents, MCP servers | `%APPDATA%\CherryStudio\Data\cherrystudio.sqlite` (SQLite, WAL mode, Drizzle migrations in `resources\migrations\sqlite-drizzle`) |
| Skill library | `%APPDATA%\CherryStudio\Data\Skills\<skill>\SKILL.md` |
| Skill mirror for agents | `%APPDATA%\CherryStudio\Data\Agents\.claude\skills\<skill>` |
| Built-in provider and model list | `resources\provider-registry\providers.json`, `models.json`, `provider-models.json` |

Version 2 no longer keeps settings in IndexedDB or localStorage. Everything is in the SQLite file.

**API keys are stored in plain text** in `user_provider.api_keys` (a JSON list of `{id, key, label, isEnabled}`).
Anyone who can read your user profile can read them. This is how Cherry works, not something this installer adds.

## Official ways in (the fall-back, or `-UseLinks`)

Cherry registers the `cherrystudio://` URL protocol. Three links matter:

1. **Provider + key**: `cherrystudio://providers/api-keys?data=<base64 JSON>`
   JSON: `{"id": "nvidia", "name": "NVIDIA", "baseUrl": "https://integrate.api.nvidia.com/v1", "apiKey": "nvapi-..."}`
   (`type` is optional.) Cherry opens Settings > Providers and shows a confirmation window; OK creates or
   updates the provider and adds the key. Adding `v=1` makes Cherry write the decoded payload, key
   included, to its debug log, so the installer leaves `v` out.
   Base URL: Cherry adds `/v1` itself unless the URL already ends with a version, so
   `https://integrate.api.nvidia.com` and `https://integrate.api.nvidia.com/v1` both work.
2. **MCP server**: `cherrystudio://mcp/install?servers=<base64 JSON>`
   JSON: `{"mcpServers": {"omnibridge": {"command": "C:\\...\\omnibridge.exe", "args": ["serve"], "description": "..."}}}`
   Allowed keys per server: `name, description, type, command, args, env` (stdio) or
   `name, description, type, baseUrl, headers` (sse / streamableHttp). Cherry shows a preview; servers
   installed this way start **switched off and untrusted**, so the user switches OmniBridge on.
3. **Navigation**: `cherrystudio://navigate/settings/provider`, `.../agents`, `.../knowledge`.

**Assistants** can be imported from a JSON file (Library > Assistants > Import Assistant, from a file or a
raw.githubusercontent.com / gist URL). Format: a list of
`{"name", "emoji", "group": [..], "prompt", "description", "regularPhrases": [], "type": "agent"}`.
The import does not carry a model or MCP servers: the user picks those.

**Skills**: Cherry scans `Data\Skills` and adds any new folder with a valid `SKILL.md` to its catalog
(`agent_global_skill` table, source `local`), then copies it into the agent mirror folder. Copying a folder
there is the supported way to add a skill; it shows up after Cherry restarts.

There is **no official way** to set the default model, add models to a provider, create an agent, or attach
an MCP server to an assistant from outside the app. Those take a few clicks, so the installer writes them
directly (next section).

## What the installer writes (Cherry closed, backup first, one transaction)

| Table | Change |
|---|---|
| `user_provider` (`nvidia`) | adds the key to `api_keys` (no duplicates), `is_enabled = 1`; a custom endpoint, if any, is set back to `https://integrate.api.nvidia.com/v1` |
| `user_model` | `nvidia::nvidia/nemotron-3-ultra-550b-a55b` and `nvidia::nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`, linked to their registry presets |
| `preference` | `chat.default_model_id = "nvidia::nvidia/nemotron-3-ultra-550b-a55b"` |
| `mcp_server` | `omnibridge`, stdio, `omnibridge.exe serve`, active, trusted |
| `assistant` + `assistant_mcp_server` | "Architect" with the prompt from `presets/architect-prompt.md`, Nemotron 3 Ultra, OmniBridge attached, first in the list |
| `topic` + `message` | an empty chat with the Architect: a topic (UUIDv7 id, first `order_key`, newest `last_activity_at`) and its one virtual root message (`role 'root'`, `data {"parts": []}`), exactly what Cherry's `TopicService.createTx` makes |
| `preference` | `app.onboarding.provider_setup.status = "completed"` if it was `"pending"` (the provider-setup wizard is done by the installer); on a fresh install only, `app.privacy.data_collection.enabled = false` |

## Fresh installs and opening the chat

- Cherry creates `cherrystudio.sqlite` on its first start and seeds it (72 preset providers, `nvidia`
  included). `app_state` key `seedRunner:bootstrapCompleted` marks the end of seeding. The installer starts
  Cherry once, waits for that key and the `nvidia` row, then closes only the Cherry processes it started.
- First start shows the onboarding page while `app.onboarding.provider_setup.status` is `"pending"` (the
  default). With `"completed"`, Cherry goes straight to the app but shows its privacy-policy window once
  (`app.privacy.policy_version` empty). The installer leaves that window to the user: they accept it.
- `cherrystudio://navigate/app/chat?topicId=<id>` opens that chat (`handleNavigateProtocolUrl`: allowed
  route, the query is kept). Cherry reads a `cherrystudio://` argument on a cold start too
  (`handleArgvForUrl(process.argv)`), so the installer starts `Cherry Studio.exe "<link>"` and does not
  depend on the protocol being registered.
- Without a link Cherry opens on the launchpad (`getSidebarDefaultLandingUrl`), and the chat tab opens the
  last used topic, else the newest one (`/topics/latest`).

The backup goes to `%LOCALAPPDATA%\cherry-architect\backups\<date-time>\cherrystudio.sqlite`. To undo, close
Cherry and copy it back over `%APPDATA%\CherryStudio\Data\cherrystudio.sqlite` (delete the `-wal` and
`-shm` files next to it first).

Agents (the `agent` table, type `pi-durable`) also need workspace folders that Cherry makes itself, so the
installer does not create agents. Make one in Cherry: Agents > New, paste `presets/architect-prompt.md`,
pick Nemotron 3 Ultra.

## Models

- Builder: `nvidia/nemotron-3-ultra-550b-a55b` (Cherry name "Nemotron 3 Ultra 550B A55B"). Text only, 1M context.
- Vision for `vision-check`: tried in order `nvidia/nemotron-3.5-super-vl-120b-a12b` (not in Cherry's
  list in Dec 2026, may not exist), `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` (in Cherry's list, takes
  images), `nvidia/nemotron-nano-12b-v2-vl`, `google/gemma-3-12b-it`. `look.py --list-models` shows which
  ones a key can use.
