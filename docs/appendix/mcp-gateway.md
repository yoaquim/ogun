# Appendix: MCP gateway and plugins

Reference for og's MCP gateway (`og mcp`).

## Adding a server

`ogun mcp add` registers a server with the gateway and gives it to sandboxes, in one step:

```bash
ogun mcp add db-cub --url https://mcp.db.example.com/cub   # register it, and give it to the repo here
ogun mcp add db-cub --repo ~/Projects/acme/widgets         # already registered: give it to another repo
ogun mcp add notes --url https://mcp.notes.example.com/mcp --all   # every sandbox on this profile's Macs

ogun mcp                               # each server's login, and the repos that get it
```

| Part | Does |
|---|---|
| `--url <url>` | registers the server (`sbx mcp add <server> --url <url>`), https only. Leave it out for a server already registered; give it for one that isn't |
| the repo | the repo you're in, or `--repo <folder>`: the server goes on its entry's `mcp` list, under the same owner rules as the rest of the registry ([Per project](#per-project)). A repo with no entry gets one, with its owner |
| `--all` | the registry's top-level list instead, as `{"name": …, "profiles": [<this Mac's profile>]}`: the server was registered on this Mac, and a registry may serve several. With no profile, a plain name, for every Mac |
| the login | a server whose login isn't `authorized` opens the browser at a terminal, or prints the `ogun mcp auth` line anywhere else |
| loading | into the running sandboxes it was given to (with `--all`, every one), live. After a new login, into every running sandbox that uses it. A stopped one gets it at its next attach |

Everything that can refuse is checked before anything is registered: a bad name or URL, a folder
that names no owner or isn't the repo an entry describes (one nested inside another folder under
the owner's, say), an entry that can't prove it's this repo's, a registry whose `mcp` list isn't
a list, `--url` for a server already registered, or none for one that isn't. A refused add changes neither the gateway nor the
registry, and a server already on the list changes nothing.

- A server's name is yours to pick.
- Registrations are host-global and survive `sbx env rm`. Register only the servers this Mac uses.
- For a service with a database per project, say, give each repo its own server.

## Per project

og's registry (`registry.json` in its config folder) declares which servers a sandbox gets:

| List | Applies to |
|---|---|
| top-level `mcp` | every sandbox. An entry `{"name": …, "profiles": ["work"]}` reaches every sandbox on those Macs only (by og profile); with no profile, none |
| a repo entry's `mcp` | that repo's sandboxes, and **only** when the entry declares an `owner` and the sandbox's path names that owner. A same-named repo under another owner, or any directory that isn't the repo the entry describes, never gets that repo's servers |

`ogun` attaches them right after the create with `sbx mcp load <server> --sandbox <name>`,
which reuses the registration's URL and OAuth, and loads them again on every attach
([Logging in again](#logging-in-again) says why). `.sbxenv.yaml` **can't** name gateway servers:
each `mcp.servers` entry needs a `url` or `command`, and sbx rejects name-only entries.

A server added to a repo's list by hand reaches its existing sandboxes on their next attach, or now
with `ogun mcp load <name>`; `ogun mcp add` loads it at once.
For a one-off outside the registry, pass `--static-mcp <server>` when creating by
hand. With none of these, the sandbox would be in dynamic mode (`mcp-find` / `mcp-add`):
deny those two tools in the agent's settings inside the sandbox, so it can't attach a server
it wasn't given.

## Logging in again

A sandbox's gateway keeps the credentials each server was loaded with. Logging in again on
the Mac doesn't reach a sandbox that's already running: its calls to that server keep failing until
the server is loaded into it again. `sbx mcp load` does that live, without restarting the
session.

| Command | Does |
|---|---|
| `ogun mcp` | every server the registry names, plus any other sbx has: its login status (`authorized`, `needs-refresh`, …; `registered` for one without OAuth, `not-registered` for a name sbx doesn't know) and the repos that get it |
| `ogun mcp auth <server>` · `--all` | `sbx mcp auth` for the registry's OAuth servers only (a header-secret or local server has no login), then reloads each into every running sandbox that uses it |
| `ogun mcp load <name>` | what an attach does, without attaching: log in again what needs it, then reload that sandbox's servers. A running sandbox only, since `sbx mcp load` attaches to one; `ogun <name>` starts a stopped one and reloads |

Every `ogun <name>` and `ogun attach <name>` checks the sandbox's servers first. A login that
isn't `authorized` opens the browser at a terminal, or prints the `ogun mcp auth` line
anywhere else. Then each server is loaded again. Before sbx v0.47 a login had no refresh
token, so it expired into `needs-refresh` on its own; from v0.47, one `ogun mcp auth --all`
gets each server a refresh token.

## Tool names inside a sandbox

The gateway is a single MCP server that Claude Code names `mcp-gateway`. Everything it
exposes is `mcp__mcp-gateway__<tool>`: its own `mcp-exec`, `code-mode`, `mcp-find`, `mcp-add`,
`mcp-config-set`, and the attached servers' tools under their native names. There are no
`mcp__<server>__*` tools, so a skill's `allowed-tools` lists `mcp__mcp-gateway__*`,
never a per-server pattern.

A registry may serve several Macs, so `ogun mcp` lists only this Mac's servers: a top-level entry scoped to other profiles, or a repo not checked out here, belongs to another Mac. A server every sandbox uses goes at the top level, as `{"name": "search"}`; `"profiles": ["home"]` keeps one to the Macs whose og profile is named there.

Two servers of one service in one sandbox would expose colliding tool names, so give a sandbox
one server of each service.

A server loaded **after** a Claude session started is reachable only through `mcp-exec`
until the session restarts. `ogun` loads everything before the session it attaches starts.

## Local stdio servers: the trap

`sbx mcp add x --command npx --args some-mcp` runs **on the Mac**, as you, outside every
sandbox. That's the host-local server sandboxes exist to avoid. Only register a local server
you'd install as a host application after reading it.

## Plugin marketplaces

`marketplaces.json` in og's config folder, one entry per marketplace inside a top-level
`marketplaces` object, keyed by its name:

```json
{"marketplaces": {"acme-kit": {"path": "~/Projects/acme/plugins", "profiles": ["work"]}}}
```


| Field | Meaning |
|---|---|
| `path` | the clone on the Mac, `~/`-relative |
| `profiles` | the og profiles whose sandboxes get it |

og only mounts each clone read-only at its own path. A repo entry can also ask for one under
any profile with `"marketplaces": ["acme-kit"]`, under the same owner gate as `mcp`. Turning its
plugins on is up to what you set up inside the sandbox (a provision command, or by hand):
Claude Code needs the mounted clone in its settings, for example:

```json
"extraKnownMarketplaces": { "acme-kit": { "source": { "source": "directory", "path": "/Users/<you>/Projects/acme/plugins" } } },
"enabledPlugins": { "widgets@acme-kit": true }
```

- The key must equal the `name` in the clone's `.claude-plugin/marketplace.json`, because
  Claude Code registers a marketplace under that name.
- A local-directory plugin loads in place, so nothing lands in `~/.claude/plugins/cache`.
- If `/plugin` shows it as not installed, run `claude plugin install widgets@acme-kit`
  inside once.
- The template build never touches the repo. The files come from the Mac's disk, not GitHub.
