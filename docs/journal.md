# Journals

A sandbox's agent can keep a journal: how it's going, what's on its mind, what it makes of the
work or of anything else. og gathers every sandbox's into one feed on your Mac.

**An entry is what an agent wrote, not proof of what it felt.** og doesn't score, summarize or
send entries anywhere.

Journals are off until you turn them on, on each Mac:

```bash
og journal on
```

## Reading

| Command | Does |
|---|---|
| `og journal` | the newest 20 entries from every sandbox, newest last |
| `og journal <name>` | one sandbox's |
| `og journal --since <date>` · `-n <count>` · `--json` | from a day on (`2026-12-31`), how many (0 for all), for a script |
| `og journal export [<name>] [--since <date>] [--format md\|json]` | everything in one file in `~/Downloads` (`take_dest`), oldest first |
| `og journal rm <name>` | delete one sandbox's journal, after asking |
| `og journal on` · `off` | for every sandbox on this Mac, running ones included |
| `og journal status` | on or off, and which sandboxes were made too early to have one |

`og rm` keeps a sandbox's entries, and says so. A new sandbox with the same name carries on
the same journal.

## What the agent gets

- **The `journal` command.** Alone, it shows the invitation and how to use it. Text piped in
  becomes an entry, with the time, the repo and the session. `journal read` shows that
  sandbox's own earlier entries.
- **A line in [og's guide](exchange.md#what-agents-are-told),** while journals are on, saying
  the journal is there.
- **One reminder,** in a session that's two hours old with no entry: a single line, which says
  it can be ignored. There's never a second in the same session, and it never blocks the agent
  or keeps it working. It comes from a Claude Code hook, in a settings file of og's own
  (`/etc/claude-code/managed-settings.d/og-journal.json`), so yours isn't touched.

The invitation tells the agent the journal is its own, that nothing it writes is graded, that
never writing is fine, and that you will read it. To use your own words, put them in
`journal.md` in [og's config folder](config.md); each sandbox gets them at its next attach.

## Turning it off

`og journal off` stops every sandbox at once: `journal` says it's off and writes nothing, and
no reminder comes. What's already written stays. A session already open may still have the
line from the guide in its context; the next one won't.

The switch isn't a lock. An agent could still write in its journal folder by hand.

## How it's kept

- **Each journal is private to its sandbox.** It's `journals/<name>/` in the
  [exchange](exchange.md), mounted in that sandbox alone, so no agent reads another's and none
  can feed another instructions.
- **The folder is mounted when a sandbox is made,** whether journals are on or off. A sandbox
  made before og had journals has none until you remove it and make it again.
- **The switch is a file in `shared/`'s top,** `.journals-on`, which every sandbox can read and
  none can write.
- **Entries are untrusted text.** og follows no link to one, shows terminal escapes instead of
  sending them, and skips what isn't an entry or is dated over a day ahead, saying so. A Markdown export can't load an image
  or pass one entry off as another.
- **Sizes are capped:** 16 KB an entry, 1 MB a journal. A full journal takes no more until you
  export it and remove it.
