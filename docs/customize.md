# Make sandboxes yours

A new sandbox has Claude Code, og's own tools (`jq socat`) and your repo. Everything else you
add yourself, and og runs or mounts what you name without knowing what's in it:

| You want | Use | Section |
|---|---|---|
| your `CLAUDE.md`, settings and hooks | a setup folder and a provision command | [Your Claude setup](#your-claude-setup) |
| your skills | `skills_dir` | [Skills](#skills) |
| your plugins | `marketplaces.json` | [Plugins](#plugins) |
| MCP servers | the registry's `mcp` | [MCP servers](#mcp-servers) |
| a few apt packages | `apt_tools` | [Packages and tools](#packages-and-tools) |
| heavier tools, ready at create | a template | [Packages and tools](#packages-and-tools) |
| one config file, without its neighbours | the `files` folder | [Single files](#single-files) |
| folders of yours, to read | `host_ro_mounts` | [Files and repos](#files-and-repos) |
| other repos, beside this one | the registry's related repos | [Files and repos](#files-and-repos) |

Settings go in `~/.config/ogun/config.toml`, shared or per profile; the registry and the
rest sit beside it ([og's config folder](config.md)). A sandbox gets most changes at its next
attach; mounts and templates at its next create.

## Your Claude setup

A sandbox's Claude starts with nothing of yours. Keep what it should have in one folder on the
Mac, mount it into every sandbox, and have a script there copy it into place:

```text
~/sandbox-setup/
  provision.sh     # runs inside every sandbox
  CLAUDE.md        # your instructions for the agent
  settings.json    # Claude Code settings: permissions, hooks, plugins
```

```toml
# ~/.config/ogun/config.toml
host_ro_mounts = "~/sandbox-setup"
provision = "~/sandbox-setup/provision.sh"
```

```bash
#!/usr/bin/env bash
# ~/sandbox-setup/provision.sh: runs inside the sandbox, at create and on every attach
set -euo pipefail
here="$(dirname "${BASH_SOURCE[0]}")"
mkdir -p ~/.claude
cp "$here/CLAUDE.md" ~/.claude/CLAUDE.md
cp "$here/settings.json" ~/.claude/settings.json
```

- **Where it runs.** `provision` runs inside the sandbox, in a login shell (`bash -lc`) that
  starts in the repo's checkout, after og's tools and Claude Code are in place, at create, on every attach and with `--sync`. It
  must be safe to run again.
- **Its script must be in the sandbox.** A mounted folder keeps its Mac path inside, so the
  same path works on both sides, and a leading `~/` in either setting is your Mac's home.
  Mounts are read-only and live: an edit on the Mac is seen inside at once, and copied into
  place on the next attach.
- **A failure stops a create.** A provision command that exits non-zero stops the create
  (or `--sync`), saying so. On a plain attach it warns and the session still starts, maybe
  without what it sets up; run `og <name> --sync` to set it up again.
- **Tell the agent how to work.** og's own guide gives the agent its sandbox's name and the
  og lines to ask you for ([What agents are told](exchange.md#what-agents-are-told)); your
  `CLAUDE.md` is where it learns what to do when a request is blocked or a workflow push refused
  ([What a provision command should tell the agent](setup.md#what-a-provision-command-should-tell-the-agent)).

Keep secrets out of this folder: every sandbox can read it. A secret goes to one sandbox with
`og pass` ([Secrets](secrets.md)).

### Keeping your setup elsewhere

The folder can be anywhere: your dotfiles, a repo, wherever your Claude setup already lives.
Name it in both settings, or link `~/sandbox-setup` to it; links work:

- **A linked folder.** og mounts the folder the link points to, and makes the same link
  inside the sandbox, so `~/sandbox-setup/provision.sh` runs there as it does on the Mac. The
  same goes for a plugin marketplace whose path is a link.
- **Linked skills.** Every link in `skills_dir` arrives in the store as what it points to,
  resolved where it is on the Mac. A link to nothing, or to a folder that holds it, is left
  out and said.
- **A link to something outside the mounts** (a `CLAUDE.md` that links to `~/notes/agent.md`)
  points at nothing inside: og mounts only what you name. At create it says which link, and
  which folder to add to `host_ro_mounts` for it.

Mount the files you want, not all of `~/.claude`: it holds your sessions and project
history. Copy `settings.json` into place rather than linking it: Claude Code writes to it,
and the mount is read-only. `CLAUDE.md` can be a link to the mounted file, so an edit on the
Mac reaches every sandbox at once.

## Single files

A mount shows a sandbox everything in the folder, files git ignores included. To give it one
config file and nothing beside it, put the file in `files/` in og's config folder. og copies
what's there into the sandbox's home and never mounts it. Where a file sits says where it goes:

```text
~/.config/ogun/files/
  all/                      # every sandbox
    .config/ripgrep/config  #   → ~/.config/ripgrep/config
  repos/acme/cub/           # only the sandboxes of acme's cub
    .npmrc                  #   → ~/.npmrc
```

- **Whose files.** `repos/<owner>/<repo>/` always names both, even for a repo the registry
  lists by its name alone. A repo gets its own only from its place in a
  [project folder](sandboxes.md), or the path its registry entry gives. At the same path, the
  repo's own file wins over the one in `all/`.
- **When.** At create, on every attach and with `--sync`, before the provision command, so that
  can use them. Each copy replaces the file inside, whatever was changed there. A file you take
  out of the folder stays in the sandboxes that have it. If a path changes from a file to a
  folder, or back, the copy fails until you remove the old one in the sandbox.
- **Links.** A link to something else in `files/` is copied as what it points to, and `files`
  may itself be a link. A link that leads out of the folder, or to nothing, stops the copy.
- **Keys.** So does a key [`protected_keys`](appendix/flags-and-env.md#settings) keeps out, and a locked private
  key og can't tell from one: put it in a file of its own, with its `.pub` beside it. So does a
  private key of a kind ssh can't read. This guards against mistakes and isn't a guarantee: og
  doesn't recognise a key that's encoded again (in base64, say), or a locked one beside another
  key's `.pub`.
- **A stopped copy copies nothing**, and names the file. It stops a create before anything is
  made, and a `--sync`; on a plain attach it warns and the session still starts.
  But a file `protected_keys` names that og can't read or identify stops an attach too.

Files keep their permissions; an empty folder isn't copied. With a
login key in the [ssh keys folder](sandboxes.md#ssh-no-agent-keys-on-purpose), a `.ssh/config` is
left out, since og writes that file itself. After a copy with `.config/git/config` or anything in
`.ssh/`, ssh is set up again, so commit signing stays on. Git puts `~/.gitconfig` above both, so
leave signing settings out of one you copy: they'd name a key the sandbox doesn't have. What og
and [OpenAPPA](appa.md) keep in the home (`.config/sbx/`, `.config/appa/`, `.local/share/appa/`,
`.local/bin/clappa`) is never copied either.

Keep secrets out of here too: a sandbox's agent can read whatever is copied in. They go through
`og pass` ([Secrets](secrets.md)).

### Which profile a sandbox runs under

og writes this Mac's profile name to `~/.config/sbx/og-profile` inside each sandbox, before the
provision command runs, so one script can serve several Macs. With no profile there's no file:

```bash
# in provision.sh
case "$(cat ~/.config/sbx/og-profile 2>/dev/null)" in
  work) git config --global user.email me@work.example.com ;;
esac
```

## Skills

```toml
skills_dir = "~/sandbox-setup/skills"
```

og mirrors that folder into sbx's shared skills store, which every sandbox mounts, at each
create, with `--sync`, and when you run `og skills`. og leaves the store's files read-only, so
one sandbox can't plant a skill for the rest.

## Plugins

A plugin marketplace is a clone on your Mac, mounted read-only into the sandboxes you name:

```json
{"marketplaces": {"acme-kit": {"path": "~/Projects/acme/plugins", "profiles": ["work"]}}}
```

That's `marketplaces.json` in og's config folder: every sandbox on a Mac whose profile is
`work` mounts it, at its own path. A repo's registry entry can ask for one too. og only
mounts it; turning its plugins on is your `settings.json`'s job, which the setup above copies
in. The fields, and the settings Claude Code needs:
[Appendix: plugin marketplaces](appendix/mcp-gateway.md#plugin-marketplaces).

## MCP servers

Register a server once on the Mac, then name who gets it in the registry:

```bash
sbx mcp add tracker --url https://mcp.tracker.example.com
sbx mcp add db-cub --url https://mcp.db.example.com/cub
og mcp auth tracker      # a server that logs in with OAuth opens the browser
```

```json
{"mcp": ["tracker"],
 "repos": {"cub": {"owner": "acme", "mcp": ["db-cub"]}}}
```

In `registry.json`, the top-level `mcp` reaches every sandbox (an entry
`{"name": …, "profiles": ["work"]}`, only those Macs'), and a repo entry's `mcp` that repo's
sandboxes alone. og loads them at create and on every attach; the
login stays on the Mac. The details: [Appendix: MCP gateway](appendix/mcp-gateway.md).

## Packages and tools

A few apt packages, in every sandbox and template:

```toml
apt_tools = "ripgrep fd-find postgresql-client"
```

og installs them with its own at create and with `--sync`. A failed install is said, and the
sandbox goes on without them.

Anything heavier (a language toolchain, a CLI from its own installer) belongs in a template:
a recipe, `templates/<name>.sh` in og's config folder, that og builds into an image new
sandboxes start from, so a create doesn't install it each time:

```bash
#!/usr/bin/env bash
# templates/work.sh
# egress: sh.rustup.rs,static.rust-lang.org
# runtime-egress: index.crates.io,static.crates.io

curl -fsSL --proto '=https' --tlsv1.2 https://sh.rustup.rs -o /tmp/rustup-init.sh
sh /tmp/rustup-init.sh -y --profile minimal --no-modify-path
sudo ln -sf ~/.cargo/bin/cargo ~/.cargo/bin/rustc ~/.cargo/bin/rustup /usr/local/bin/
cargo --version
```

```bash
og template work
```

A sandbox uses the template its repo's registry entry names, else the one named after this
Mac's profile. The headers name the hosts the build, and later each sandbox, may reach. No
logins or secrets in a recipe: every sandbox made from it would share them
([Templates](templates.md)).

Something your setup script downloads needs its host allowed: approve it for one sandbox
when it's asked for, or list it in a template's `runtime-egress` ([Network](network.md)).

## Files and repos

Folders of yours that every sandbox should read (reference docs, shared configs):

```toml
host_ro_mounts = "~/sandbox-setup:~/Documents/reference"
```

Colon-separated, `~/` your home, globs allowed, each skipped when it isn't there. They're
mounted read-only at their own paths, at create. Name only what a sandbox may safely read:
never credentials.

Other repos one repo's sandbox should see, read-only:

```bash
cd ~/Projects/acme/cub
og project add widgets      # cub's sandboxes mount widgets read-only
```

([Related repos](sandboxes.md#related-repos-ogun-project)). Files to hand over once, rather
than mount, go through the [file exchange](exchange.md): `og give`.

## Examples

### AWS

og doesn't set up AWS. The proxy can't inject AWS credentials (requests are signed rather
than carrying a token), so access lives inside each sandbox as a short-lived SSO session:

- **The CLI:** install it from your setup script, or in a template's recipe so it's baked in.
- **Profiles:** mount the folder holding your AWS config and point `AWS_CONFIG_FILE` at it
  from your setup script, or have the script write one. A config holds identifiers only;
  no keys or sessions leave the Mac.
- **Login:** run `aws sso login --profile <p> --use-device-code` inside the sandbox and
  approve the code in the Mac's browser. The sandbox asks you to approve the login's hosts
  the first time, as it does any host outside the baseline
  ([network](network.md#what-the-baseline-leaves-out)).

### The Mac's fonts

For a sandbox to render with the Mac's fonts (a browser, a PDF tool), mount the font
folders and point fontconfig at them from your setup script:

```toml
host_ro_mounts = "~/sandbox-setup:~/Library/Fonts:/Library/Fonts"
```

```bash
# in provision.sh: the mounts keep their Mac paths
mkdir -p ~/.config/fontconfig
{ echo '<?xml version="1.0"?>'; echo '<fontconfig>'
  for d in /Users/*/Library/Fonts /Library/Fonts; do [ -d "$d" ] && echo "  <dir>$d</dir>"; done
  echo '</fontconfig>'; } > ~/.config/fontconfig/fonts.conf
```
