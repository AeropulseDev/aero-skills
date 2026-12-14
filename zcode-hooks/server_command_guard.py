"""ZCode PreToolUse guard for server and outward commands run through Bash.

Aeropulse rule (root AGENTS.md): the agent does not go to servers and does not push on its own,
only by the owner's direct command and a confirmed card of actions. A rule in a prompt is easy to
overlook mid-task, so this hook turns it into a confirmation window: a Bash command that runs
ssh/scp to a server, changes or enters docker containers (read-only queries pass), does git push or
clasp push/run/deploy is handed to the user as "ask" before it runs. For Bash a hook "ask" always
opens the prompt, whatever the permission mode (zcode.cjs: Bash has no prepareApproval, so the
approval gate is always "ask").
Fails open: any internal error lets the command through.

Only the command position counts: `grep ssh`, `git commit -m "docker"`, comments and paths are not
commands, nor are heredoc bodies unless they are fed to a shell (`bash -s <<EOF`, `cat <<EOF | bash`).
Command lists are followed through && || ; | ( ), $( ), backticks, xargs, find -exec, wsl, sh -c and
eval. Not seen: what scripts and interpreter code run inside.

As a hook:  payload as JSON on stdin (tool_name, tool_input.command).
            Exit 0 with {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision":
            "ask", "permissionDecisionReason": "..."}} on stdout = the user is asked;
            exit 0 without output = nothing to confirm.
By hand:   python server_command_guard.py "<command>"   (what the hook would ask about, if anything)
           python server_command_guard.py --selftest     (built-in cases)
"""
import base64
import json
import re
import sys

TAIL = ("По правилам владельца такие команды — только по его прямой команде и подтверждённой карточке "
        "действий. Разрешай, только если эта команда согласована.")

RULES = {
    "ssh": "`ssh` — вход на сервер",
    "slogin": "`ssh` — вход на сервер",
    "mosh": "`mosh` — вход на сервер",
    "autossh": "`ssh` — вход на сервер",
    "scp": "`scp` — копирование файлов на сервер или с сервера",
    "sftp": "`sftp` — обмен файлами с сервером",
    "plink": "`plink` — вход на сервер",
    "pscp": "`pscp` — копирование файлов на сервер или с сервера",
    "psftp": "`psftp` — обмен файлами с сервером",
    "docker": "`docker` — контейнеры сервера или стенда",
    "docker-compose": "`docker-compose` — контейнеры сервера или стенда",
    "podman": "`podman` — контейнеры сервера или стенда",
    "podman-compose": "`podman-compose` — контейнеры сервера или стенда",
}
RSYNC = "`rsync` — копирование файлов на сервер или с сервера"
GIT_SUBCOMMANDS = {"push": "`git push` — отправка коммитов в удалённый репозиторий"}
CLASP_SUBCOMMANDS = {
    "push": "`clasp push` — выкат кода Apps Script",
    "run": "`clasp run` — запуск функции Apps Script",
    "deploy": "`clasp deploy` — публикация версии Apps Script",
    "undeploy": "`clasp undeploy` — снятие версии Apps Script",
}
GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix",
                  "--config-env"}

# docker: only what enters a container or changes something asks; a subcommand not listed here asks too
DOCKER_READONLY = {"version", "info", "images", "ps", "ls", "logs", "inspect", "stats", "top", "port",
                   "diff", "search", "events", "history", "df"}
DOCKER_GROUPS = ("system", "container", "image", "volume", "network")
COMPOSE_READONLY = {"ps", "logs", "top", "port", "config", "images", "version", "events", "ls", "status"}
DOCKER_REMOTE = {"-H", "--host", "-c", "--context"}  # a daemon other than the local one
COMPOSE_VALUE_OPTS = ("-f", "--file", "-p", "--project-name", "--profile", "--project-directory",
                      "--env-file", "--parallel")

# programs that only run the command named after them -> options that take their value separately
WRAPPERS = {
    "sudo": "-C -c -D -g -h -p -r -R -t -T -u -U".split(),
    "doas": "-C -u".split(),
    "sshpass": "-e -f -P -p".split(),
    "nice": "-n".split(),
    "env": "-C -P -S -u".split(),
    "timeout": "-k -s".split() + ["--kill-after", "--signal"],
    "time": "-f -o".split(),
    "xargs": "-D -E -I -J -L -P -R -S -a -d -n -o -s".split(),
    "wsl": "-d -e -u".split() + ["--cd", "--distribution", "--exec", "--shell-type", "--user"],
    "exec": ["-a"],
    "command": [],
    "nohup": [],
    "builtin": [],
    "winpty": [],
    "setsid": [],
}
SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "fish", "cmd", "powershell", "pwsh")
POSIX_SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "fish")
SHELL_C = ("-c", "/c", "//c", "/k", "//k", "-command", "-cmd", "-encodedcommand", "-enc")
CLUSTER_C = re.compile(r"-[a-zA-Z]*c[a-zA-Z]*")  # bash -lc, sh -xc: the command string follows
SHELL_READERS = ("sh", "bash", "zsh", "dash", "ksh", "source", ".")  # read commands from stdin

ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
REMOTE_SPEC = re.compile(r"^([^/\s:]+):")  # host:path, user@host:path: no slash before the first colon

REDIRECTS = ("<", ">", ">>", "<<", "<<-", "<<<", ">&", "<&", ">|", "&>", "&>>")
OPS3 = ("<<<", ";;&", "&>>")
OPS2 = ("&&", "||", ";;", ";&", "<<-", ">>", "<<", ">&", "<&", ">|", "&>", "|&")
KEYWORDS = ("then", "else", "elif", "do", "if", "while", "until", "!", "time", "fi", "done", "esac",
            "function")


def program(word):
    """Command word -> program name (basename, lower case, no .exe/.cmd/.bat); None for NAME=value."""
    if ASSIGN.match(word):
        return None
    w = re.split(r"[\\/]", word)[-1].lower()
    for suf in (".exe", ".cmd", ".bat"):
        if w.endswith(suf):
            w = w[:-len(suf)]
    return w


def skip_options(words, i, value_opts):
    """Index of the first word after the options; `--` ends them too."""
    while i < len(words) and words[i].startswith("-"):
        opt = words[i]
        i += 2 if opt in value_opts else 1
        if opt == "--":
            break
    return i


def subcommand(args, value_opts):
    """The subcommand of a multi-command program: the first word that is not an option."""
    j = 0
    while j < len(args) and args[j].startswith("-"):
        j += 2 if args[j] in value_opts else 1
    return args[j] if j < len(args) else ""


def match_shell(args, name):
    """`bash -c "..."` and the like: the text after -c is a command of its own; a script file is not seen."""
    posix = name in POSIX_SHELLS
    for j, a in enumerate(args):
        a = a.lower()
        if a in SHELL_C or posix and CLUSTER_C.fullmatch(a):
            if j + 1 == len(args):
                return None
            text = args[j + 1]
            if a in ("-encodedcommand", "-enc"):
                text = base64.b64decode(text).decode("utf-16-le", "replace")
            else:
                text = " ".join(args[j + 1:])
            hits = find(text)
            return hits[0] if hits else None
    return None


def match_exec(args):
    """find … -exec cmd … ; — the words from -exec to `;` or `+` are a command."""
    j = 0
    while j < len(args):
        if args[j] in ("-exec", "-execdir", "-ok", "-okdir"):
            j += 1
            seg = []
            while j < len(args) and args[j] not in (";", "+"):
                seg.append(args[j])
                j += 1
            hit = match_words(seg)
            if hit:
                return hit
        j += 1
    return None


def match_git(args):
    """git [global options] push … — also through `submodule foreach`, which runs in every submodule."""
    j = 0
    while j < len(args) and args[j].startswith("-"):
        j += 2 if args[j] in GIT_VALUE_OPTS else 1
    if j >= len(args):
        return None
    sub, rest = args[j], args[j + 1:]
    if sub == "push":
        return GIT_SUBCOMMANDS["push"]
    if sub == "submodule" and "foreach" in rest:
        hits = find(" ".join(rest[rest.index("foreach") + 1:]))
        return hits[0] if hits else None
    return None


def match_docker(args, compose):
    """docker [options] <subcommand> …: read-only subcommands pass, everything else asks
    (a subcommand not known as read-only asks too). `compose` = the program is docker-compose."""
    label = RULES["docker-compose" if compose else "docker"]
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] in DOCKER_REMOTE:
            return label
        i += 2 if compose and args[i] in COMPOSE_VALUE_OPTS else 1
    if compose:
        sub, rest = "compose", args[i:]
    elif i >= len(args):
        return None  # --version and the like
    else:
        sub, rest = args[i], args[i + 1:]
    if sub == "compose":
        j = skip_options(rest, 0, COMPOSE_VALUE_OPTS)
        return None if j < len(rest) and rest[j] in COMPOSE_READONLY else label
    if sub in DOCKER_GROUPS:
        return None if rest and rest[0] in DOCKER_READONLY else label
    return None if sub in DOCKER_READONLY else label


def match_program(name, args):
    if name in ("docker", "docker-compose"):
        return match_docker(args, name == "docker-compose")
    if name in RULES:
        return RULES[name]
    if name == "git":
        return match_git(args)
    if name == "clasp":
        return CLASP_SUBCOMMANDS.get(subcommand(args, ("--auth", "--cwd")))
    if name == "rsync" and any(len(m.group(1)) > 1 for m in (REMOTE_SPEC.match(a) for a in args)
                               if m):
        return RSYNC  # one letter before the colon is a drive: C:\…, a local copy
    return None


def match_words(words):
    """First guarded command among the words of one simple command: its label or None."""
    i = 0
    while i < len(words):
        name = program(words[i])
        if name is None:  # NAME=value before the command: GIT_TERMINAL_PROMPT=0 git push
            i += 1
            continue
        if name in WRAPPERS:
            if name == "command" and any(a in ("-v", "-V") for a in words[i + 1:]):
                return None  # command -v ssh looks the name up, it does not run it
            i = skip_options(words, i + 1, WRAPPERS[name])
            if name == "timeout":
                i += 1  # the duration
            if name in ("xargs", "wsl"):
                return match_words(words[i:])
            continue
        if name in SHELLS:
            return match_shell(words[i + 1:], name)
        if name == "eval":
            hits = find(" ".join(words[i + 1:]))
            return hits[0] if hits else None
        if name == "find":
            return match_exec(words[i + 1:])
        return match_program(name, words[i + 1:])
    return None


def reads_stdin(words):
    """A shell (or source) command that takes its commands from stdin: no script file is named."""
    if program(words[0]) in ("source", ".") or "-s" in words[1:]:
        return True
    return skip_options(words, 1, ("-o", "-O", "--rcfile", "--init-file", "--exce-rcfile")) >= len(words)


def heredoc_end(s, i, delim, tabs):
    """(position of the newline that ends a heredoc body, the body): its last line is `delim`."""
    n, start, prev = len(s), i, i
    while True:
        j = s.find("\n", i)
        end = n if j < 0 else j
        line = s[i:end].rstrip("\r")
        if (line.lstrip("\t") if tabs else line) == delim:
            return end, s[start:prev]
        if j < 0:
            return end, s[start:end]
        prev, i = j, j + 1


def subst_end(s, i):
    """s[i] starts a command substitution — `$(…)`, `$((…))` or a backtick —: index just past its end."""
    n = len(s)
    if s[i] == "`":
        j = i + 1
        while j < n and s[j] != "`":
            j += 2 if s[j] == "\\" else 1
        return j + 1
    depth = 0
    while i < n:
        c = s[i]
        if c in "'\"":
            i += 1
            while i < n and s[i] != c:
                i += 2 if c == '"' and s[i] == "\\" else 1
        elif s.startswith("$(", i):
            depth += 1
            i += 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth <= 0:
                return i + 1
        i += 1
    return n


def lex(text):
    """Shell string -> [("op", text) | ("word", text) | ("heredoc", body)], quotes removed."""
    toks, buf, pending = [], [], []  # buf: the word being collected; pending: heredoc delimiters
    state = {"quoted": False, "delim": None}  # delim: the next word is a heredoc delimiter
    s, i, n = text, 0, len(text)

    def word_end():
        if buf or state["quoted"]:
            if state["delim"] == "<<<":
                toks.append(("heredoc", "".join(buf)))  # here-string
            elif state["delim"] is None:
                toks.append(("word", "".join(buf)))
            else:
                pending.append(("".join(buf), state["delim"] == "<<-"))
            state["delim"] = None
        del buf[:]
        state["quoted"] = False

    while i < n:
        c = s[i]
        if c in " \t\r":
            word_end()
            i += 1
        elif c == "\n":
            word_end()
            for d, tabs in pending:  # the bodies follow the line that opened them
                i, body = heredoc_end(s, i, d, tabs)
                toks.append(("heredoc", body))
            pending = []
            toks.append(("op", "\n"))
            i += 1
        elif c == "#" and not buf:  # a comment starts a word
            word_end()
            i = s.find("\n", i)
            i = n if i < 0 else i
        elif c == "'":
            j = s.find("'", i + 1)
            j = n if j < 0 else j
            buf.append(s[i + 1:j])
            state["quoted"] = True
            i = j + 1
        elif c == '"':
            state["quoted"] = True
            i += 1
            while i < n and s[i] != '"':
                if s[i] == "\\" and i + 1 < n and s[i + 1] in '$`"\\\n':
                    i += 1
                    if s[i] == "\n":
                        i += 1
                        continue
                elif (s[i] == "$" and s[i + 1:i + 2] == "(") or s[i] == "`":  # runs inside the quotes too
                    word_end()
                    j = subst_end(s, i)
                    toks.append(("op", "("))
                    toks.extend(lex(s[i + 1:j - 1]))
                    toks.append(("op", ")"))
                    i = j
                    state["quoted"] = True
                    continue
                buf.append(s[i])
                i += 1
            i += 1
        elif c == "\\":
            if i + 1 < n and s[i + 1] != "\n":
                buf.append(s[i + 1])
            i += 2
        elif c == "$" and s[i + 1:i + 2] == "(":  # command or arithmetic substitution
            word_end()
            i += 3 if s[i + 2:i + 3] == "(" else 2
            toks.append(("op", "("))
        elif s[i:i + 2] in ("<(", ">("):  # process substitution
            word_end()
            toks.append(("op", "("))
            i += 2
        elif c == "`":
            word_end()
            j = i + 1
            while j < n and s[j] != "`":
                j += 2 if s[j] == "\\" else 1
            toks.append(("op", "("))
            toks.extend(lex(s[i + 1:j]))
            toks.append(("op", ")"))
            i = j + 1
        elif c in "|&;()<>":
            op = next((o for o in OPS3 + OPS2 if s.startswith(o, i)), c)
            if buf and "".join(buf).isdigit() and op[0] in "<>":
                del buf[:]  # file descriptor of a redirection: 2>&1
            else:
                word_end()
            if op in ("<<", "<<-", "<<<"):
                state["delim"] = op
            toks.append(("op", op))
            i += len(op)
        else:
            buf.append(c)
            i += 1
    word_end()
    return toks


def find(text):
    """Labels of the guarded commands of a shell string (unique, in order); [] = nothing to confirm."""
    hits, cur, expect, target, in_for = [], [], True, False, False
    pipe, bodies = [], []  # commands of the current pipeline; heredoc and here-string texts fed to it
    after_function = False

    def flush():
        hit = match_words(cur) if cur else None
        if hit and hit not in hits:
            hits.append(hit)
        if cur:
            pipe.append(cur)

    def end_pipe():
        # a heredoc or here-string runs only where a shell reads it: bash -s <<EOF, cat <<EOF | bash
        if bodies and any(program(c[0]) in SHELL_READERS and reads_stdin(c) for c in pipe):
            for body in bodies:
                for h in find(body):
                    if h not in hits:
                        hits.append(h)
        del pipe[:]
        del bodies[:]

    for kind, val in lex(text):
        if kind == "op":
            if val in REDIRECTS:
                target = True
            else:
                flush()
                if val not in ("|", "|&"):
                    end_pipe()
                cur, expect, target = [], True, False
            continue
        if kind == "heredoc":
            bodies.append(val)
            continue
        if target:  # redirection target or heredoc delimiter: not a command
            target = False
            continue
        elif expect and after_function:  # the name in `function name {`: not a command
            after_function = False
        elif expect and val in ("for", "select"):
            in_for = True
        elif in_for:  # the word list of `for … in …; do`
            in_for = val != "do"
        elif expect and (val in KEYWORDS or val in ("{", "}")):
            after_function = val == "function"
        elif expect:
            cur, expect = [val], False
        else:
            cur.append(val)
    flush()
    end_pipe()
    return hits


CASES = [  # (command, text of the expected label; None = nothing to confirm)
    ("ssh -p 22 root@1.2.3.4 'docker ps'", "`ssh`"),
    ("ssh -o BatchMode=yes server true && echo ok", "`ssh`"),
    ("scp app.db user@host:/backup/", "`scp`"),
    ("GIT_TERMINAL_PROMPT=0 GCM_INTERACTIVE=never git push", "`git push`"),
    ("cd /c/projects/app && git -C sub push origin master", "`git push`"),
    ("for r in a b; do git -C \"$r\" push; done", "`git push`"),
    ("git -c core.askPass= push 2>&1 | tail -3", "`git push`"),
    ("git --git-dir=x/.git push", "`git push`"),
    ("docker compose -f prod.yml up -d", "`docker`"),
    ("docker-compose restart api", "`docker-compose`"),
    ("docker exec app sh -c 'grep -c TOKEN .env'", "`docker`"),
    ("docker compose exec api sh", "`docker`"),
    ("docker cp app:/app/.env .", "`docker`"),
    ("docker system prune -af", "`docker`"),
    ("docker container prune", "`docker`"),
    ("docker context ls", "`docker`"),
    ("docker -H ssh://prod ps", "`docker`"),
    ("docker --version", None),
    ("docker ps -a --format '{{.Names}}'", None),
    ("docker images --format '{{.Repository}}:{{.Tag}}'", None),
    ("docker info --format '{{.ServerVersion}}'", None),
    ("docker logs --tail 50 api", None),
    ("docker image ls", None),
    ("docker volume ls", None),
    ("docker compose -f prod.yml logs --tail 50 api", None),
    ("docker compose ps", None),
    ("docker-compose logs --tail 50 api", None),
    ("echo $(ssh host uptime)", "`ssh`"),
    ("bash -c 'git push'", "`git push`"),
    ("eval \"ssh host 'ls'\"", "`ssh`"),
    ("find . -name '*.yml' -exec docker compose -f {} up -d \\;", "`docker`"),
    ("cat hosts | xargs -n 1 ssh uptime", "`ssh`"),
    ("rsync -av --progress app/ deploy@host:/opt/app/", "`rsync`"),
    ("clasp push", "`clasp push`"),
    ("wsl -d Ubuntu -- git push", "`git push`"),
    ("timeout 20 ssh host true", "`ssh`"),
    ("nohup docker compose up -d >/dev/null 2>&1 &", "`docker`"),
    ("time git push", "`git push`"),
    ("winpty docker restart api", "`docker`"),
    ("if ssh host 'test -f /opt/app/aero.db'; then echo yes; fi", "`ssh`"),
    ("{ git push; } 2>&1 | tee log", "`git push`"),
    ("git push &> push.log", "`git push`"),
    ("ssh.exe -i ~/.ssh/id_deploy deploy@10.0.0.1", "`ssh`"),
    ("echo ssh", None),
    ("echo \"git push\"", None),
    ("grep -rn \"docker\" . | head", None),
    ("git commit -m 'ssh-туннель и docker compose'", None),
    ("git status --porcelain && git log --oneline -3", None),
    ("cd docker && ls -la", None),
    ("ls ssh/", None),
    ("cat > x.sh <<'EOF'\ngit push\nssh host\nEOF\nbash --version", None),
    ("cat <<EOF > note.txt\ndocker compose up -d\nEOF\necho done", None),
    ("# ssh host\necho ok", None),
    ("python -c \"import subprocess; print('ssh')\"", None),
    ("python - <<'PY'\nprint('git push')\nPY", None),
    ("rsync -av a/ b/", None),
    ("rsync -av C:/src D:/dst", None),
    ("git -C app log -3", None),
    ("git ls-remote origin | head -1", None),
    ("git 2>&1 | head", None),
    ("clasp pull", None),
    ("./deploy.sh", None),
    ("bash x.sh", None),
    ("echo a > docker && cat docker", None),
    ("bash -s <<'EOF'\ngit push\nEOF", "`git push`"),
    ("cat <<'SH' | bash\nssh host uptime\nSH", "`ssh`"),
    ("cat <<'SH' | bash -s\nssh host uptime\nSH", "`ssh`"),
    ("bash -o pipefail -s <<'EOF'\ngit push\nEOF", "`git push`"),
    ("bash <<<'ssh host uptime'", "`ssh`"),
    ("source <<'EOF'\ndocker restart api\nEOF", "`docker`"),
    ("cat <<'EOF' | grep ssh\nssh host\nEOF", None),
    ("cat hosts | bash <<'SH'\nwhile read h; do echo $h; done\nSH", None),
    ("bash x.sh <<'EOF'\ngit push\nEOF", None),
    ("command -v ssh", None),
    ("wsl bash -lc \"git push\"", "`git push`"),
    ('cmd.exe //c "git push"', "`git push`"),
    ("function x { ssh host; }; x", "`ssh`"),
    ('echo "$(git push 2>&1)"', "`git push`"),
    ("git submodule foreach 'git push'", "`git push`"),
    ("2>/dev/null ssh host true", "`ssh`"),
]


def reason(hits):
    return "Хук server_command_guard: " + "; ".join(hits) + ". " + TAIL


def selftest():
    bad = 0
    for cmd, want in CASES:
        got = find(cmd)
        if not (not got if want is None else bool(got) and want in got[0]):
            bad += 1
            print("FAIL %-70s -> %s" % (json.dumps(cmd, ensure_ascii=False)[:70], got or "—"))
    print("%d cases, %d failed" % (len(CASES), bad))
    return 1 if bad else 0


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--selftest":
        return selftest()
    if len(sys.argv) >= 2:  # by hand: the command is the argument
        hits = find(" ".join(sys.argv[1:]))
        print(reason(hits) if hits else "подтверждения не требует")
        return 0
    payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    command = (payload.get("tool_input") or {}).get("command") if payload.get("tool_name") == "Bash" else None
    hits = find(command) if isinstance(command, str) else []
    if hits:
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                      "permissionDecisionReason": reason(hits)}}
        sys.stdout.buffer.write((json.dumps(out) + "\n").encode("ascii"))
        sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.exit(main())
    except Exception:
        sys.exit(0)  # fail open: a broken guard must not block commands
