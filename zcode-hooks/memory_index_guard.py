"""ZCode PreToolUse guard for the memory index (MEMORY.md).

The ZCode loader keeps at most 25,000 characters and 200 lines of MEMORY.md and drops whole lines
from the end, silently. This hook refuses the Edit/Write that would take an index past a softer
budget, so the cut never happens. Fails open: any internal error lets the tool call through.

As a hook: payload as JSON on stdin (tool_name, tool_input).
           Exit 2 with the reason on stderr = the call is denied with that reason; exit 0 = allowed.
By hand:   python memory_index_guard.py --status <memory_dir>   (read-only report on one index)
"""
import io
import json
import os
import re
import sys

ZCODE_LIMIT_CHARS = 25_000  # hardcoded in the ZCode bundle, not configurable
ZCODE_LIMIT_LINES = 200
BUDGET_CHARS = 20_000
BUDGET_LINES = 150
LINE_MAX = 400

ADVICE = ("Строку индекса сократи до ~150 знаков, детали перенеси в файл заметки; "
          "новая поправка по старой теме — дополни заметку, а не добавляй строку.")
LINE_FORM = re.compile(r"^- \[[^\]]+\]\([^)]+\)\s*—\s*\S")


def loaded(text):
    """What the loader counts: no frontmatter, no top-level HTML comments, trimmed, LF."""
    t = re.sub(r"^---\s*\n[\s\S]*?---\s*\n?", "", text)
    t = re.sub(r"<!--[\s\S]*?-->", "", t)
    return t.replace("\r\n", "\n").strip()


def utf16_len(s):
    return len(s.encode("utf-16-le")) // 2


def violations(text):
    t = loaded(text)
    lines = t.split("\n") if t else []
    out = []
    n = utf16_len(t)
    if n > BUDGET_CHARS:
        out.append("индекс %d знаков — больше бюджета %d (жёсткий предел ZCode %d, хвост отбрасывается молча)"
                   % (n, BUDGET_CHARS, ZCODE_LIMIT_CHARS))
    if len(lines) > BUDGET_LINES:
        out.append("%d строк — больше %d" % (len(lines), BUDGET_LINES))
    long_lines = [(i + 1, utf16_len(l)) for i, l in enumerate(lines) if utf16_len(l) > LINE_MAX]
    if long_lines:
        out.append("слишком длинные строки (номер: знаков): %s — норма до 200"
                   % ", ".join("%d: %d" % (i, k) for i, k in long_lines[:5]))
    return out


def is_memory_index(tool_input):
    path = str(tool_input.get("file_path") or "").replace("\\", "/")
    return (os.path.basename(path).lower() == "memory.md"
            and os.path.basename(os.path.dirname(path)).lower() == "memory")


def resulting_text(tool, tool_input):
    if tool == "Write":
        return str(tool_input.get("content") or "")
    old = io.open(tool_input["file_path"], "rb").read().decode("utf-8-sig")
    a, b = str(tool_input.get("old_string") or ""), str(tool_input.get("new_string") or "")
    if not a or a not in old:
        return None  # the Edit itself will fail; nothing to guard
    return old.replace(a, b) if tool_input.get("replace_all") else old.replace(a, b, 1)


def status(memory_dir):
    text = io.open(os.path.join(memory_dir, "MEMORY.md"), "rb").read().decode("utf-8-sig")
    t = loaded(text)
    lines = t.split("\n") if t else []
    lens = sorted((utf16_len(l) for l in lines), reverse=True)
    notes = [f for f in os.listdir(memory_dir) if f.endswith(".md") and f != "MEMORY.md"]
    print("индекс: %d знаков из %d бюджета (жёсткий предел ZCode %d); строк %d из %d; заметок %d"
          % (utf16_len(t), BUDGET_CHARS, ZCODE_LIMIT_CHARS, len(lines), BUDGET_LINES, len(notes)))
    if lens:
        print("строки: медиана %d, максимум %d знаков; длиннее 200: %d"
              % (lens[len(lens) // 2], lens[0], sum(1 for x in lens if x > 200)))
    found = violations(text)
    print("замечания: " + ("; ".join(found) if found else "нет"))
    odd = [i + 1 for i, l in enumerate(lines) if not LINE_FORM.match(l)]
    if odd:
        print("строк не по форме «- [Заголовок](файл.md) — когда применять»: %d (строки %s%s)"
              % (len(odd), ", ".join(str(i) for i in odd[:6]), ", …" if len(odd) > 6 else ")"))


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--status":
        return status(sys.argv[2]) or 0
    payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    tool = str(payload.get("tool_name") or "")
    tool_input = payload.get("tool_input") or {}
    if tool not in ("Edit", "Write") or not isinstance(tool_input, dict) or not is_memory_index(tool_input):
        return 0
    new = resulting_text(tool, tool_input)
    if new is None:
        return 0
    found = violations(new)
    if found:
        sys.stderr.buffer.write(("MEMORY.md не записан: " + "; ".join(found) + ". " + ADVICE + "\n").encode("utf-8"))
        sys.stderr.buffer.flush()
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.exit(main())
    except Exception:
        sys.exit(0)  # fail open: a broken guard must not block edits
