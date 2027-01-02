# Sandboxes

A **session sandbox** is where you work: one Docker Sandbox per repo, holding a private clone
of it. `ogun` creates it the first time and attaches you every time after that. Exiting
Claude only detaches. The clone, unpushed branches and the SSO session all stay until
`ogun rm`.

## Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Creating: ogun (first run)
    Creating --> Attached: setup done
    Creating --> [*]: a check refused, or setup failed
    Attached --> Detached: exit Claude
    Detached --> Attached: ogun, or ogun attach NAME
    Detached --> Attached: ogun NAME --sync
    Detached --> [*]: ogun rm NAME
    Attached --> [*]: exit with --rm
```

### Name and owner

- **Name.** The directory's name, with a leading dot or dash dropped (`~/.scratch` becomes
  `scratch`). `--name` overrides it. `inbox`, `shared` and `boxes` are reserved.
- **Owner.** The folder under `~/Projects` picks the GitHub token:
  `~/Projects/acme/shop` → `acme`. `--org` or `--item` override it. See
  [Secrets](secrets.md#github-tokens).
- **Outside `~/Projects`.** A registry entry can place a repo by exact `path`, for example
  `"~/work/site"` with an `owner`. That path then counts as the owner's folder, for the
  token and the repo's other grants. Only the exact path counts, the entry's key must be the
  path's basename (or `<owner>/<basename>`), and a `path` inside `~/Projects` is ignored. Anywhere else, `ogun` shows a menu of the vault's tokens
  (terminals only). Without a terminal it uses the personal token, so scripts should pass
  `--org` or `--item`.

### Where the repo is inside

A repo with a remote is **cloned inside the sandbox from that remote**, into
`/home/agent/Projects/<repo>` (named for your projects folder), and the session starts there.
Nothing of the repo's folder on your Mac is mounted, so a file git ignores, like a `.env`, isn't
in the sandbox. `og give` hands one over on purpose.

- It clones `origin`, or the first remote on a server when there is no `origin`, at the remote's
  default branch. Your other remotes and push addresses are added, without any user or token an
  address holds. A folder or a server on your Mac is left out.
- Commits inside are made with the git name and email your Mac uses for that repo, unless the
  sandbox already has its own (from its [template](templates.md)).
- Commits on your Mac that no remote has won't be inside. `ogun` warns and goes on: push first
  to have them there.
- GitHub is cloned over HTTPS with the sandbox's token. Any other server needs what the sandbox
  has by then: a [secret grant](secrets.md) for it and a git helper its [template](templates.md)
  sets. One that needs no secret goes in the [repo's own egress](network.md#a-repos-own-egress)
  with `"write": true`, as a clone over HTTPS sends a `POST`. `ogun` sets ssh up for
  GitHub only, so an ssh address on another server needs its template to handle that too.
- Git LFS files come as pointers, since [the network rules](network.md) block their download.
  Allow it for that sandbox, then run `git lfs pull` in it.
- A clone that fails stops with git's reason, and the new sandbox is removed. So is one you stop
  with Ctrl-C before its repo is in.
- sbx still needs a folder as the workspace, so `ogun` makes an empty one per sandbox in its state
  folder (`~/.local/state/ogun/workspaces/`). That is the path `sbx ls` shows. It goes with the
  sandbox, unless something was written in it: then it's kept, and said.

Related repos are still mounted read-only, git-ignored files included. So is the folder of a repo
with no remote, or none `ogun` can clone from, which it warns of: a folder on your Mac, a
server on the Mac itself (`localhost`), or an address that needs a git helper (`codecommit::…`). sbx makes its own clone of it, and the folder itself is
readable inside at `/run/sandbox/source`. A sandbox made before this keeps working as it was made.

### A folder that isn't a repo

A sandbox needs a git repo: sbx would mount anything else read-write. Run `ogun` in a folder that isn't one and, at a terminal, it asks
to make it one (`git init` and an empty first commit) before asking anything else. Your
files stay uncommitted, and the sandbox still reads them, read-only, at
`/run/sandbox/source`. A folder that holds more than one project, or credentials, is refused
instead, repo or not: your home or above, `~/Projects`, an owner's folder
(`~/Projects/personal`), the exchange, or anything in a hidden home folder or `~/Library`
unless its own repo is rooted there (`~/.scratch`). The root of the repo a folder is in is
checked the same way, so a repo at `~` makes nothing under it a workspace. Without a
terminal it only refuses. A repo
with no commit yet is offered the empty first commit; if that commit fails (no git identity,
signing, a hook), the `git init` it followed is undone.

### What a create does

| # | Step |
|---|---|
| 1 | **refuses** unless sbx is signed in to Docker (otherwise: run `og login`), ssh-agent forwarding is off, `~/.ssh/sandbox` holds nothing trusted and your [single files](customize.md#single-files) can be copied |
| 2 | picks the [template](templates.md) and reserves the exchange box |
| 3 | writes `.sbxenv.yaml`: an empty folder as the workspace (the repo itself, when it has [no remote](#where-the-repo-is-inside)), plus read-only mounts (below), and lists them |
| 4 | mirrors skills, then `sbx env create`, approving sbx's plan of that same file: what sbx printed shows only if the create fails (or with `-vv`) |
| 5 | records the decision (template, why, mounts, the clone) |
| 6 | probes the new sandbox for an ssh-agent, and removes it if one answers |
| 7 | loads the repo's MCP servers |
| 8 | applies the baseline egress; for a repo with a remote, does step 10's pushes, egress, secret grants and GitHub token now, then clones it; installs `jq socat` and any apt tools `apt_tools` names, updates Claude Code, writes [og's guide for the agent](exchange.md#what-agents-are-told), copies in your [single files](customize.md#single-files), runs the provision command (`provision`, yours), copies ssh keys, sets up [Docker inside the sandbox](#docker-inside-a-sandbox), puts og ship's script (`workflow-push-request.sh`) in `~/.local/bin` |
| 9 | with `--appa` or a template's `# appa: on` only: sets the GitHub token, installs the pinned [OpenAPPA](appa.md) and turns it on, or removes the sandbox if it can't |
| 10 | sets HTTPS remotes, allows GitHub pushes to this repo's own remotes only ([Network](network.md#pushes-to-github)) and the [repo's own egress](network.md#a-repos-own-egress) and (without OpenAPPA) the GitHub token; for a private GitHub repo without OpenAPPA, prints a `NO OPENAPPA` warning; then attaches |

Every attach also writes og's guide for the agent, copies in your [single files](customize.md#single-files) and runs the provision command again, sets HTTPS remotes and the push rules again, brings the [repo's own egress](network.md#a-repos-own-egress) in line with the registry, restarts the Docker relay if a restart stopped it, writes og ship's script again, and sweeps the exchange. In a sandbox with
[OpenAPPA](appa.md), it then checks OpenAPPA is ready and starts `clappa` instead of `claude`. `--sync` re-runs
the skills mirror, the agent probe and the setup half of step 8 (tools, Claude Code, og's
guide, your single files, the provision command, ssh keys, Docker).

### Docker inside a sandbox

A sandbox runs its own Docker, but its containers can't reach the internet the way the
sandbox's shell does. sbx's proxy only serves traffic sent to it by address, at an address
containers can't reach, and it re-signs HTTPS with its own certificate. Container traffic it
intercepts instead is reset for npm, PyPI and GitHub, the baseline's read-only rules.
og's `sandbox-scripts/sandbox-docker.sh` fixes that at setup and on every attach:

- a relay (`socat`) on the Docker bridge's gateway, port 3128, to sbx's proxy;
- Docker's proxy setting (`~/.docker/config.json`), so every container and build sends HTTPS
  through the relay. HTTPS only: plain HTTP between containers (`http://minio:9000`) stays
  direct;
- the proxy's certificate at `~/.docker/sbx-ca/ca.crt`, exported as `DOCKER_EXTRA_CA_DIR`.
  Docker can pass settings into containers but not files, so each project's build trusts it
  itself: pass the folder as a build context (`docker build --build-context
  extra-ca="$DOCKER_EXTRA_CA_DIR" …`) and, in the Dockerfile, copy `ca.crt` into the image's
  CA folder and update its trust store. A build run outside a sandbox gets no such folder,
  so make that step skip when it's empty.

Docker Hub is in the baseline read-only ([Network](network.md#sandboxes-default-deny-egress)): every sandbox pulls
images with no approval, and none can push one.

The export is its only line in `/etc/sandbox-persistent.sh`. Nothing there starts the relay:
that file runs before every command, and a start that hangs would hang them all. A sandbox
restart stops the relay until the next attach, which starts it again: `og attach <name>`.

### What's mounted

| Mount | Access |
|---|---|
| the repo | not mounted: [cloned inside](#where-the-repo-is-inside). With no remote, sbx's own clone, the host checkout readable at `/run/sandbox/source` |
| host folders `host_ro_mounts` names (none by default) | read-only, live, at their own paths ([make sandboxes yours](customize.md#files-and-repos)) |
| related repos from the registry | read-only |
| the file exchange | per path, see [Exchange](exchange.md) |
| `~/.ssh/sandbox`, when it exists | read-only |
| a plugin marketplace's clone, where it applies | read-only |

## Related repos: `ogun project`

Stand in the repo you're setting up, and name what it should see:

```bash
cd ~/Projects/personal/cub
ogun project add widgets              # cub's sandboxes mount widgets read-only
ogun project add widgets --write      # …and cub's token may push to it
ogun project add https://github.com/acme/widgets   # cub's sandboxes may push there, no checkout needed
ogun project add                      # pick from this owner's checkouts
ogun project ls                       # every entry and its grants
```

- `widgets`, `personal/widgets` and `~/Projects/personal/widgets` all name the same repo.
- Grants land in og's registry (`registry.json` in its [config folder](config.md)): edit it
  with care, since it decides what sandboxes get. They take effect at the **next create**; a GitHub address (`repos.push`) at the next
  attach ([Network](network.md#pushes-to-github)).
- Refused, with a reason: cross-owner grants, non-checkouts, symlinks escaping the owner
  tree, and granting a repo to itself. A repo the registry hasn't seen gets an entry seeded.

The same registry also holds each repo's MCP servers, GitHub org override, template and
plugin marketplaces. Per-repo capabilities only apply when the entry declares an `owner` and
the path is the repo it describes. That way a same-named repo under another owner never
inherits them.

### Two owners, one repo name

An entry is keyed `<owner>/<repo>`, or `<repo>` alone for the `owner` it declares. So
`~/Projects/acme/shop` and `~/Projects/globex/shop` each get their own:

```json
{"repos": {
  "shop":      {"owner": "globex", "mcp": ["notes"]},
  "acme/shop": {"repos": {"read": ["acme/api"], "write": []}}
}}
```

A checkout looks up its owner's key first, then the bare name. A bare entry that declares
another owner is that owner's repo: this one has no entry, and nothing is said about it.
An owner-keyed entry takes its owner from its key; one whose `owner` names someone else is
refused, with a warning. `og project add` in a repo whose bare name is another owner's
seeds `<owner>/<repo>`. Two entries that place the same `path` for different owners place
it for neither, with a warning, so their order in the file never picks the token.

## Removing

```bash
ogun rm <name>            # refuses if anything would be lost
ogun rm <name> --force    # removes anyway
```

`ogun rm` refuses while the sandbox has unpushed commits, uncommitted work (in the checkout
or any worktree of it, the sandbox's own workspace searched wherever it was mounted from), background Claude jobs
mid-turn or waiting on you, or an open terminal (`ogun attach`, `ogun sh`, ssh). It names the branches holding the commits. A commit counts as pushed when a remote
branch has it or a pull request on GitHub does, so squash merging and deleting the branch leaves nothing to warn about; the
check asks github.com for its pull requests, and when it can't, those commits count as unpushed. Other servers
count for what was last fetched from or pushed to them, except one on the sandbox's `localhost` or own name, which
saves nothing, like a folder in the sandbox: it goes away too. That
check ignores Claude Code's worktrees folder (each worktree is checked on its own), og's own
files and read-only mounts. Past it, `ogun rm` asks a y/N, checks once more after a
yes, and removes the sandbox, running or not. With no terminal to ask at it removes nothing. `--force` skips
the check and the question. `--if-clean` removes only when nothing would be lost (no unpushed or uncommitted work,
no Claude session mid-turn or waiting on you, no open terminal), and otherwise keeps it and
says why. Removing deletes the sandbox's record, and its folder in the exchange unless `out/` still holds
files you haven't taken.

## SSH: no agent, keys on purpose

**No ssh-agent.** sbx forwards the Mac's ssh-agent by default, and the agent may hold
your signing key. `ogun` refuses to create a sandbox, or build a
template, while `ssh.agentForwardingEnabled` reads anything but `false`. It sets the value
itself, but the daemon only applies it on restart, which interrupts running sandboxes, so
that part is yours, once per Mac:

```bash
sbx settings set ssh.agentForwardingEnabled false && sbx daemon restart   # sbx ≥ 0.42.1
```

Until that restart, `ogun` probes every new sandbox for an agent and removes one that still
reaches it. `--sync` probes too, and stops the attach if an agent answers.

**Keys on purpose.** Put keys you want sandboxes to use in `~/.ssh/sandbox`, a real
directory. It's mounted read-only into every sandbox, and setup copies its keys to
`~/.ssh/sandbox-keys/` with a `github.com` SSH config that never uses an agent. Every sandbox
can read and copy them, so use deploy keys or a GitHub signing-only key, never a key `protected_keys` names.
`ogun` refuses the folder if it holds a trusted signing key or a symlink. HTTPS with the
sandbox's token stays the default; SSH is opt-in (`git@github.com:…` remotes), except in the
workspace repo: there `ogun` turns GitHub SSH remotes into HTTPS, with a rewrite rule that
holds even when a sandbox start puts your Mac's remotes back.

**Signed commits.** A key named `signing` turns on commit signing in every sandbox that
mounts the folder. Make it without a passphrase, since there's no agent to unlock it, and
register its `.pub` on GitHub as a *Signing* key:

```bash
mkdir -m 700 -p ~/.ssh/sandbox
ssh-keygen -t ed25519 -N '' -C 'sandbox signing' -f ~/.ssh/sandbox/signing
gh ssh-key add ~/.ssh/sandbox/signing.pub --type signing --title 'sandbox signing'
```

GitHub shows the commits as Verified only when the commit email is verified on that account.
Details: [Appendix: the secrets proxy](appendix/secrets-proxy.md#the-sshsandbox-folder).

The mount is **live**: a file you drop in later is readable in every running sandbox at
once, before any check. `ogun` re-checks it and refreshes the copies on `ogun <name> --sync`.

Probe details and refusal rules: [Appendix: the secrets proxy](appendix/secrets-proxy.md#the-ssh-agent-guard).
