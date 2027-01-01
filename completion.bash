# shellcheck shell=bash
# og's tab completion, for og (and ogun, the same command): source this file from a shell
# profile, bash's or zsh's, as setup.sh says. It defines completion and nothing else. `og help` lists
# every command (the table in src/ogun/help.py). It runs on any bash from 3.2, the one a
# Mac ships, and zsh gets the same answers from it (completion.zsh).

# zsh sourcing this: its own glue, beside this file, and nothing below (zsh reads a file
# a command at a time, so it never parses what follows). zsh sets $0 to the file it sources
if [ -n "${ZSH_VERSION:-}" ]; then
    # the file being sourced, whatever $0 is set to; eval, so bash never parses zsh's syntax
    eval '_OG_DIR=${${(%):-%x}:A:h}'
    # shellcheck source=/dev/null
    . "$_OG_DIR/completion.zsh"; return
fi

# og's own folder, this file's, wherever it was sourced from
_OG_DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)"
# _og_run <og args…> — this folder's og, for what completion asks of it: its folders
# and the MCP servers. og reads its own settings (~/.config/ogun/config.toml)
_og_run() { "$("$_OG_DIR/bin/venv")/bin/og" "$@"; }

# The folders completion reads are og's settings (~/.config/ogun/config.toml or the
# environment), as og resolves them: _og_dirs asks og once per shell, before
# completion's helpers run in their subshells, and keeps the answer (a shell opened
# before a settings change keeps the old one). Without og yet: the shell's own value,
# else og's default. A Tab on the command word, or on a word starting with -, starts
# no og: it takes what's already known (_og_dirs --known).
_og_dirs() {
    [[ -n "${_OG_DIRS_READ:-}" ]] && return 0
    _OG_D_EXCHANGE=${OG_EXCHANGE:-$HOME/sandboxes.noindex} _OG_D_PROJECTS=${OG_PROJECTS:-$HOME/Projects}
    _OG_D_STATE=${XDG_STATE_HOME:-$HOME/.local/state}/ogun _OG_D_TEMPLATES=${XDG_CONFIG_HOME:-$HOME/.config}/ogun/templates
    [[ "${1:-}" == --known ]] && return 0
    local k v
    while IFS=$'\t' read -r k v; do
        case "$k" in
            EXCHANGE) _OG_D_EXCHANGE=$v ;; PROJECTS) _OG_D_PROJECTS=$v ;;
            STATE) _OG_D_STATE=$v ;; TEMPLATES) _OG_D_TEMPLATES=$v ;;
        esac
    done < <(_og_run internal paths 2>/dev/null)
    _OG_DIRS_READ=1
}

# ── templates: recipes in og's config folder, images on this Mac ─────────────
# the recipes `og template <TAB>` offers: <name>.sh in og's templates folder
_og_template_name_ok() { [[ "$1" =~ ^[a-z0-9][a-z0-9-]{0,40}$ ]]; }   # = template.py NAME_RE (tests/sh/shared-values.test.sh)
_og_template_recipes() {   # every recipe name, sorted
    local f n
    _og_dirs
    for f in "$_OG_D_TEMPLATES"/*.sh; do
        [[ -f "$f" ]] || continue
        n=${f##*/}; n=${n%.sh}
        _og_template_name_ok "$n" && printf '%s\n' "$n"
    done
}

# ── gateway MCP servers: `og mcp`, in Python (src/ogun/mcp.py) ─────
# _og_mcp_registry — every server this Mac's registry gives, with who gets it (completion)
_og_mcp_registry() { _og_run internal mcp-registry 2>/dev/null; }
# ── sandbox file exchange ─────────────────────────────────────────────────
# completion reads a box's out/ from the host side, never from inside the sandbox

# Boxes: every sandbox's own writable out/ (and in/) lives in boxes/<name>/ (og's folders.box).
_og_exchange_box() {   # <name> → the box dir; rc 1 when the sandbox has none yet
    _og_dirs
    [[ -d "$_OG_D_EXCHANGE/boxes/$1" ]] && { printf '%s\n' "$_OG_D_EXCHANGE/boxes/$1"; return 0; }
    return 1
}

# _og_name_chars <name> — the characters alone, any length: what keeps a name
# safe in a host path, before completion reads a box (og's own check is
# core/naming.py's name_chars: tests/sh/shared-values.test.sh). A sandbox made with plain sbx
# can be named past 61 characters, so only the characters are checked here.
_og_name_chars() { [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; }

# tab completion
# give: files (and, as the first argument, sandbox names too: a file there goes to
# inbox/). take <name>: the files waiting in that sandbox's out/, read from the
# host side of the exchange, never from inside the sandbox. -o filenames makes a
# directory complete with a slash and no space, so you can keep descending.
# Every other command completes what its table entry takes, in its place: names
# where a name goes, its subcommands and flags after — never the command list.
# every command's name, as text: a Tab starts no program for it. The same list as
# src/ogun/help.py's COMMANDS (tests/sh/shared-values.test.sh)
_OG_COMP_CMDS="ls attach sh ports doctor login logout stop ssh rm net allow style skills policy log pass token give ship take scan tidy journal project mcp template help"
_og_comp_cmds() { printf '%s\n' $_OG_COMP_CMDS; }
# _og_dequote <word>: the word as typed, unquoted (with\ s, "with s, 'with s → with s):
# what a file is named, which compgen and a name compare need
_og_dequote() {
    local w=$1
    case "$w" in
        \'*) w=${w#\'}; w=${w%\'} ;;
        \"*) w=${w#\"}; w=${w%\"} ;;
        *\\*) w=$(printf '%s' "$w" | sed 's/\\\(.\)/\1/g') ;;
    esac
    printf '%s' "$w"
}
# _og_reply: COMPREPLY from its input, a line each (bash 3.2 has no mapfile)
_og_reply() { local l; COMPREPLY=(); while IFS= read -r l; do COMPREPLY+=("$l"); done; }
_og_comp_words() { _og_reply < <(compgen -W "$1" -- "$cur"); }   # <words>, against the caller's $cur
# the sandbox names og last saw (core/sbx.py keeps the file): a Tab never asks the
# sandbox daemon. No file yet (og hasn't listed on this Mac): sbx, as before. A word
# starting with - is never a name: nothing is read for it
# the owners the projects setting names: each per-owner folder's subfolders, each folder=owner's owner
_og_comp_owners() {
    local part w IFS=:
    for part in $_OG_D_PROJECTS; do
        if [[ "$part" == *=* ]]; then echo "${part##*=}"; continue; fi
        part=${part/#\~/$HOME}
        for w in "$part"/*/; do [[ -d "$w" ]] && basename "$w"; done
    done
}

# every sandbox with a journal, a removed one's too
_og_comp_journals() { local d; for d in "$_OG_D_EXCHANGE"/journals/*/; do [[ -d "$d" ]] && basename "$d"; done; }
_og_comp_names() {
    [[ "${cur:-}" == -* ]] && return 0
    _og_dirs --known   # read already for any word but the command's (_og_complete_args)
    if [[ -s "$_OG_D_STATE/sandbox-names" ]]; then cat "$_OG_D_STATE/sandbox-names"
    else sbx ls 2>/dev/null | awk 'NR>1{print $1}'; fi
}
# `--help` works anywhere in a known command (og checks every
# argument), so a word starting with `-` there is offered it too, once
_og_complete() {
    _og_complete_args
    local cur=${COMP_WORDS[COMP_CWORD]} cmd=${COMP_WORDS[1]:-}
    (( COMP_CWORD >= 2 )) && [[ -n "$cmd" && "$cur" == -* && "--help" == "$cur"* ]] || return 0
    grep -qxF -- "$cmd" < <(_og_comp_cmds) || return 0
    [[ " ${COMP_WORDS[*]:1:COMP_CWORD-1} " == *" --help "* || " ${COMP_WORDS[*]:1:COMP_CWORD-1} " == *" -h "* ]] && return 0
    [[ " ${COMPREPLY[*]} " == *" --help "* ]] || COMPREPLY+=(--help)
}
_og_complete_args() {
    local cur=${COMP_WORDS[COMP_CWORD]} prev=${COMP_WORDS[COMP_CWORD-1]:-} names box w
    local cmd=${COMP_WORDS[1]:-}
    # read here, in this shell: the helpers below run in subshells, which would lose it
    (( COMP_CWORD >= 2 )) && [[ "$cmd" != help && "$cur" != -* ]] && _og_dirs
    case "$cmd:$COMP_CWORD" in
        *:1) ;;   # the command (or a sandbox name) itself: below
        give:*)
            compopt -o filenames 2>/dev/null
            # --clip first, or right after the sandbox's name; files anywhere
            if (( COMP_CWORD == 2 )); then names="--clip $(_og_comp_names)"; elif (( COMP_CWORD == 3 )); then names=--clip; fi
            _og_reply < <(compgen -W "${names:-}" -- "$cur"; compgen -f -- "$(_og_dequote "$cur")")
            return ;;
        allow:2|net:2) _og_comp_words "--all $(_og_comp_names)"; return ;;
        net:*)   # one of the three, until one is given; the domains are yours to type
            local acts="--read-only --deny --rm"
            for w in "${COMP_WORDS[@]:3:COMP_CWORD-3}"; do case "$w" in --read-only|--deny|--rm) acts="" ;; esac; done
            _og_comp_words "$acts"; return ;;
        allow:*) _og_comp_words --read-only; return ;;
        log:*) [[ "$prev" == -n ]] && COMPREPLY=() || _og_comp_words "-n -v --json"; return ;;
        take:2|attach:2|sh:2|ssh:2|pass:2|ports:2) _og_comp_words "$(_og_comp_names)"; return ;;
        stop:*) _og_comp_words "--all $(_og_comp_names)"; return ;;
        take:*)
            COMPREPLY=()
            _og_name_chars "${COMP_WORDS[2]}" || return
            box=$(_og_exchange_box "${COMP_WORDS[2]}" 2>/dev/null) && [[ -d "$box/out" ]] || return
            # quoted here (%q), unless readline quotes them: in bash 3.2, which has no
            # compopt, -o filenames is set for the whole command (below)
            local typed fmt='%q\n'; typed=$(_og_dequote "$cur")
            type compopt >/dev/null 2>&1 || fmt='%s\n'
            _og_reply < <(compgen -W "--all" -- "$cur"
                find "$box/out" -mindepth 1 -maxdepth 1 -print0 2>/dev/null \
                    | while IFS= read -r -d '' f; do f=${f##*/}; [[ "$f" == "$typed"* ]] && printf "$fmt" "$f"; done)
            return ;;
        rm:*)   # the flag and the name, in either order: offer whichever is still missing
            local force="--force --if-clean" nm; nm=$(_og_comp_names)
            for w in "${COMP_WORDS[@]:2:COMP_CWORD-2}"; do case "$w" in --force|-f|--if-clean) force="" ;; -*) ;; *) nm="" ;; esac; done
            _og_comp_words "$force $nm"; return ;;
        pass:3) COMPREPLY=(); return ;;   # the ENV name: yours to type
        token:2) _og_comp_words "personal $(_og_comp_owners)"; return ;;
        pass:*) case "$prev" in --item|--vault|--field) COMPREPLY=() ;; *) _og_comp_words "--expose --paste --item --vault --field" ;; esac; return ;;
        template:2) _og_comp_words "ls rm $(_og_template_recipes)"; return ;;
        template:3) [[ "${COMP_WORDS[2]}" == ls ]] && _og_comp_words --json || COMPREPLY=(); return ;;
        project:2) _og_comp_words "ls add"; return ;;
        mcp:2) _og_comp_words "ls add auth load"; return ;;
        mcp:3) case "${COMP_WORDS[2]}" in ls) _og_comp_words --json ;; auth) _og_comp_words "--all $(_og_mcp_registry | cut -f1)" ;; load) _og_comp_words "$(_og_comp_names)" ;; *) COMPREPLY=() ;; esac; return ;;
        mcp:*)   # og mcp add <server>: its flags, a folder after --repo, nothing after --url
            if [[ "${COMP_WORDS[2]}" != add ]]; then COMPREPLY=()
            elif [[ "$prev" == --repo ]]; then compopt -o filenames 2>/dev/null; _og_reply < <(compgen -d -- "$(_og_dequote "$cur")")
            elif [[ "$prev" == --url ]]; then COMPREPLY=()
            else _og_comp_words "--url --repo --all"; fi
            return ;;
        project:*) case "${COMP_WORDS[2]}" in ls) _og_comp_words --json ;; add) _og_comp_words --write ;; *) COMPREPLY=() ;; esac; return ;;
        ls:2) _og_comp_words --json; return ;;
        journal:*)
            case "$prev" in --format) _og_comp_words "md json"; return ;; --since|-n) COMPREPLY=(); return ;; esac
            case "$COMP_CWORD:${COMP_WORDS[2]}" in
                2:*) _og_comp_words "export rm on off status --since -n --json $(_og_comp_journals)" ;;
                *:export) _og_comp_words "--since --format $(_og_comp_journals)" ;;
                3:rm) _og_comp_words "$(_og_comp_journals)" ;;
                *:rm|*:on|*:off|*:status) COMPREPLY=() ;;
                *) _og_comp_words "--since -n --json" ;;
            esac
            return ;;
        tidy:2) _og_comp_words --rm; return ;;
        help:2) _og_comp_words "$(_og_comp_cmds)"; return ;;
        ship:2) _og_comp_words "$(_og_comp_names)"; return ;;
        ship:*) [[ "$prev" == --* ]] && COMPREPLY=() || _og_comp_words "--remote --branch --base --commits --tree"; return ;;
        attach:*|sh:*|ssh:*|ls:*|tidy:*|policy:*|scan:*|template:*|help:*|token:*|skills:*|login:*|logout:*)
            COMPREPLY=(); return ;;
        *)  # `ogun <name> …`: the create/attach flags, and what the one before wants
            case "$prev" in
                --org) _og_comp_words "$(_og_comp_owners)" ;;
                --item|--name) COMPREPLY=() ;;
                *)  # flags may come first (`og --sync cub`): names too, until one is given
                    local have="" skip=0
                    for w in "${COMP_WORDS[@]:1:COMP_CWORD-1}"; do
                        if (( skip )); then skip=0; continue; fi
                        case "$w" in --org|--item) skip=1 ;; --name) have=1; skip=1 ;; -*) ;; *) have=1 ;; esac
                    done
                    _og_comp_words "--rm --sync --no-attach --appa --org --item --name --help ${have:+ }$([[ -n "$have" ]] || _og_comp_names)" ;;
            esac
            return ;;
    esac
    names=$(_og_comp_names)
    # the commands (_OG_COMP_CMDS, kept equal to help.py's table by tests/sh/shared-values.test.sh)
    _og_reply < <(compgen -W "$(_og_comp_cmds) --rm --sync --no-attach --appa --org --item --name --help $names" -- "$cur")
}
# -o filenames (a folder completes with a slash, files are quoted) is asked for per word with
# compopt; bash 3.2, a Mac's, has none, so there it's set for every word
if type compopt >/dev/null 2>&1; then complete -F _og_complete ogun og
else complete -o filenames -F _og_complete ogun og; fi

# Run as a script, it answers another shell (completion.zsh):
#   bash completion.bash --complete <word index> og <word>…   what a Tab offers, a line
#                                                              each, after \001files when
#                                                              they're files and folders
#   bash completion.bash --dirs                                 the folders it reads, to keep
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    case "${1:-}" in
        --complete)
            COMP_CWORD=$2; shift 2; COMP_WORDS=("$@")
            compopt() { [[ " $* " == *" filenames "* ]] && _OG_FILES=1; return 0; }
            _og_complete
            [[ -n "${_OG_FILES:-}" ]] && printf '\001files\n'
            (( ${#COMPREPLY[@]} )) && printf '%s\n' "${COMPREPLY[@]}"
            exit 0 ;;
        --dirs)
            _og_dirs
            printf '%s\n' "_OG_D_EXCHANGE=$_OG_D_EXCHANGE" "_OG_D_PROJECTS=$_OG_D_PROJECTS" \
                "_OG_D_STATE=$_OG_D_STATE" "_OG_D_TEMPLATES=$_OG_D_TEMPLATES"
            exit 0 ;;
    esac
fi
