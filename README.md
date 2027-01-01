<div align="center">

<h1><img src="docs/og-mark.svg" width="30" height="30" alt=""> ogun</h1>

**Claude Code in a sandbox per repo. Never on your Mac.**

[![test](https://github.com/yoaquim/ogun/actions/workflows/test.yml/badge.svg)](https://github.com/yoaquim/ogun/actions/workflows/test.yml)

[What it assumes](#what-og-assumes) · [Quick start](#quick-start) · [Secure by default](#secure-by-default) · [Install](#install) · [Docs](docs/README.md) · [MIT license](LICENSE)

</div>

<br>

[Docker Sandboxes](https://docs.docker.com/ai/sandboxes/) gives each agent its own VM.
`og` (or `ogun`) makes that one command per repo, and decides what each sandbox gets: its
code, its token, its network, its files.

<img src="docs/overview.svg" alt="You run og in your repo. og, on the Mac, takes the owner's GitHub token from 1Password, then creates the repo's sandbox and wires up its token, network rules and mounts. The sandbox runs Claude Code on its own clone and trades files with the Mac through the file exchange." width="100%">

## What og assumes

og is built around a few tools, and works only with them:

1. **A Mac with Docker Sandboxes.** Each sandbox is a VM that Docker Sandboxes (`sbx`) runs on
   your Mac, mounting the Mac's own folders. og doesn't run on Linux or Windows, and doesn't
   use plain Docker or devcontainers.
2. **Claude Code.** Every sandbox runs Claude Code; there's no choice of agent.
3. **GitHub, with one token per owner.** Each owner (you, or an org) gets a fine-grained
   token that lasts 60 days by default; og warns before it expires, and `og token` makes the
   next one. An org must allow fine-grained tokens. GitLab and Bitbucket aren't supported. The token can't change
   workflow files, so a change under `.github/workflows/` is pushed from your Mac, with
   `og ship`.
4. **1Password.** Tokens, and any secret you give a sandbox, are read from a 1Password vault
   with its CLI (`op`). There's no other secret store.
5. **Repos grouped by owner.** og picks a repo's token by the folder it's in:
   `~/Projects/acme/shop` gets acme's. Other folders, or a folder whose repos all belong to
   one owner, are a setting away (`projects`), and `og --org` overrides it for one run
   ([settings](docs/appendix/flags-and-env.md#settings)).

## Quick start

```bash
git clone https://github.com/yoaquim/ogun.git && cd ogun && ./setup.sh

cd ~/Projects/acme/shop     # any repo under ~/Projects/<owner>/
og token acme               # once per owner: a GitHub token, saved in 1Password
og                          # creates shop's sandbox and attaches you
og rm shop                  # done for good
```

## One sandbox per repo

Run `og` in a repo to create its sandbox; run it again to attach. Exiting Claude only
detaches. The sandbox works on its own clone, so the agent's edits never reach your checkout,
and `og rm` refuses while unpushed or uncommitted work would be lost.

| Command | |
|---|---|
| `og` · `og attach shop` | into Claude |
| `og sh shop` | a shell inside |
| `og ls` | every sandbox and its status |
| `og stop shop` · `og rm shop` | stop it, or remove it |

## Secure by default

The agent is treated as something that could be tricked. So by default:

- **The network is closed.** A sandbox reaches only a short list of hosts, and package
  registries only to download. Anything else asks you first, for that sandbox alone.
- **It works on its own copy.** The sandbox clones your repo; its edits never touch your
  checkout, and its work comes back through git.
- **Secrets stay on the Mac.** A sandbox holds placeholders; the real value is swapped in only
  on requests to the host it's for. Putting one inside is something you ask for (`--expose`).
- **Pushes are limited.** A sandbox pushes only to its own repo and the ones you list, never
  to workflow files.
- **No SSH agent.** Your keys aren't reachable from inside; GitHub remotes use HTTPS.
- **Files move through one folder.** Apart from its folder in the file exchange, what a
  sandbox sees of your Mac is read-only, and every file it hands back is checked before it
  reaches you.
- **og is pinned.** It installs from pinned, checksummed versions and never updates itself.

The sections below show how each works.

## Network

Closed by default. When the agent needs more, it asks, and you approve it for that sandbox
alone, read-only first.

| | Hosts | Why |
|---|---|---|
| **Open** | OS mirrors, GitHub's download hosts | nobody hostile can write there |
| **Read-only** | npm, PyPI, Docker Hub, github.com | installs and clones work; uploads don't |
| **Blocked** | everything else, AWS included | until you approve it |

## GitHub

Each owner's token lives in 1Password; `og token` makes and rotates it, and og warns before
it expires. Every sandbox can clone and pull, but pushes go only to its own repo and the ones
you list, so a tricked agent can't push private code into one of your public repos.

## Secrets

Secrets stay on the Mac. A sandbox holds a placeholder, and the proxy swaps in the real value
only on requests to the host it's for. `og pass` hands one sandbox one secret this way.

<img src="docs/proxy.svg" alt="The sandbox holds only a placeholder. The sbx proxy on the Mac swaps in the real token from 1Password on requests to its own API; every other host gets the fake value." width="100%">

## Files

One folder on the Mac, `~/sandboxes.noindex`, is the only way files move between the Mac and
sandboxes. `og give` puts files in; `og take` brings results out after a check, quarantining
links, executables and files that aren't what their name says.

| Folder | Inside a sandbox | For |
|---|---|---|
| `inbox/` | read-only, every sandbox | files for all of them |
| `boxes/<name>/in/` | read-only, that sandbox | files for one |
| `boxes/<name>/out/` | read-write, that sandbox | its results, for you |
| `shared/` | read-only; its own folder writable | notes between sandboxes |
| `journals/<name>/` | read-write, that sandbox | its agent's [journal](docs/journal.md), off until you turn it on |

## Templates, MCP and plugins

Templates are images built from recipes you keep in git, so a sandbox starts with its tools
installed. A recipe's header names the hosts it needs beyond the baseline, for its build and
for the sandboxes made from it.

```bash
# runtime-egress: api.orders.example
# scrub: ~/.psql_history
command -v psql >/dev/null || sudo apt-get install -y postgresql-client
```

MCP servers load per repo through sbx's gateway, with their tokens kept on the Mac. Claude
plugins mount from your marketplaces.

## OpenAPPA

An optional guard inside the session, for repos that hold something sensitive. With `--appa`,
[OpenAPPA](docs/appa.md) checks each write against what the session has read, so private data
can't land somewhere public in a way the network can't tell from normal work.

## Make it yours

og sets up only what it needs; the rest you add, and og runs or mounts it without knowing
what's in it:

| You want | Use |
|---|---|
| your `CLAUDE.md`, settings and hooks | a mounted setup folder and a `provision` script |
| one config file, without its neighbours | the `files` folder, copied in, never mounted |
| your skills, plugins, MCP servers | `skills_dir`, `marketplaces.json`, the registry's `mcp` |
| packages and toolchains | `apt_tools`, or a template baked into an image |
| folders and other repos, to read | `host_ro_mounts`, `og project add` |

Step by step, with an example setup script: [Make sandboxes yours](docs/customize.md).

## Install

Requires macOS, Docker Sandboxes (`sbx`), 1Password and its CLI (`op`), `git` and `curl`.
`./setup.sh` builds og from pinned, checksummed versions and puts `og` on your PATH; it runs
with no configuration ([setup](docs/setup.md)).

## Docs

[Overview](docs/README.md) · [Setup](docs/setup.md) · [Sandboxes](docs/sandboxes.md) ·
[Network](docs/network.md) · [Secrets](docs/secrets.md) · [Templates](docs/templates.md) ·
[File exchange](docs/exchange.md) · [Journals](docs/journal.md) · [OpenAPPA](docs/appa.md) · [Config](docs/config.md) ·
[Customizing](docs/customize.md) ·
[Testing](docs/testing.md)
