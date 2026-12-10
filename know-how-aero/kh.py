#!/usr/bin/env python3
"""kh — поиск и индекс по базе know_how (проверенное из внешних источников).

Только stdlib. База — Markdown-заметки с шапкой:

    ---
    title: Заголовок одной строкой
    url: https://…   (несколько — через запятую)
    fetched: ГГГГ-ММ-ДД
    tags: [тег1, тег2]
    ---

Теги папки лежат в её `_folder.md` и наследуются всеми заметками внутри.

    python kh.py find <слова…>                                 все слова в заметке (регистр не важен)
    python kh.py index                                         пересобрать INDEX.md — облако тегов
    python kh.py new <папка> <файл> --title … --url … --tags a,b    новая заметка с шапкой
    python kh.py check                                         заметки без шапки или тегов

Корень базы — know_how рядом с aero-skills; иначе --root или KNOW_HOW_ROOT.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys
from pathlib import Path

ROOT_SKIP = {"README.md", "INDEX.md"}
FOLDER_DOC = "_folder.md"
LINE = 200
DOCS_OUT = 12
HITS_OUT = 8
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def base(custom: str | None = None) -> Path:
    if custom:
        return Path(custom).resolve()
    env = os.environ.get("KNOW_HOW_ROOT")
    if env:
        return Path(env).resolve()
    return Path(__file__).resolve().parents[2] / "know_how"


def front(text: str) -> dict[str, str]:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    meta = {}
    for line in text[3:end].splitlines():
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip()] = value.strip()
    return meta


def front_lines(text: str) -> int:
    """Сколько строк занимает шапка (вместе с завершающим ---); 0, если её нет."""
    if not text.startswith("---"):
        return 0
    end = text.find("\n---", 3)
    return text[:end].count("\n") + 2 if end >= 0 else 0


def tagset(value: str) -> list[str]:
    tags = []
    for raw in re.split(r"[,\[\]]+", value):
        tag = raw.strip().lower().replace(" ", "-").replace("ё", "е")
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def scan(root: Path) -> tuple[list[dict], list[dict]]:
    folders: list[dict] = []
    docs: list[dict] = []
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(root)
        if "raw" in rel.parts[:-1] or (rel.parent == Path(".") and rel.name in ROOT_SKIP):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        meta = front(text)
        item = {
            "path": path,
            "rel": rel.as_posix(),
            "dir": rel.parent.as_posix(),
            "title": meta.get("title", "").strip('"“”'),
            "url": meta.get("url", ""),
            "fetched": meta.get("fetched", ""),
            "own": tagset(meta.get("tags", "")),
            "tags": [],
            "lines": text.splitlines(),
            "skip": front_lines(text),
            "text": text.lower(),
        }
        (folders if rel.name == FOLDER_DOC else docs).append(item)
    for doc in docs:
        tags = list(doc["own"])
        for folder in folders:
            if folder["dir"] == "." or doc["dir"] == folder["dir"] or doc["dir"].startswith(folder["dir"] + "/"):
                tags += [tag for tag in folder["tags"] if tag not in tags]
        doc["tags"] = tags
    return docs, folders


def snippet(line: str, words: list[str]) -> str:
    line = line.strip()
    if len(line) <= LINE:
        return line
    low = line.lower()
    pos = min((low.find(word) for word in words if word in low), default=0)
    start = max(0, pos - LINE // 4)
    return ("…" if start else "") + line[start:start + LINE] + "…"


def find(docs: list[dict], words: list[str], limit: int) -> int:
    words = [word.lower() for word in words]
    found = []
    for doc in docs:
        head = f"{doc['rel']} {doc['title']} {' '.join(doc['tags'])} {doc['url']}".lower()
        if not all(word in doc["text"] or word in head for word in words):
            continue
        hits = []
        for number, line in enumerate(doc["lines"][doc["skip"]:], doc["skip"] + 1):
            low = line.lower()
            weight = sum(word in low for word in words)
            if weight:
                hits.append((-weight, number, line))
        hits.sort(key=lambda hit: (hit[0], hit[1]))
        found.append((-sum(word in head for word in words), -len(hits), doc, hits))
    found.sort(key=lambda item: (item[0], item[1]))
    if not found:
        print(f"В know_how не нашлось: {' '.join(words)} — искать в сети, результат сохранить (kh.py new).")
        return 1
    print(f"Нашлось: заметок {len(found)}" + (f", показано {limit}" if len(found) > limit else "") + f" · запрос: {' '.join(words)}")
    for _, _, doc, hits in found[:limit]:
        print(f"{doc['rel']} — {doc['title'] or '⚑ нет заголовка'} · fetched {doc['fetched'] or '—'} · теги: {', '.join(doc['tags'][:8])}")
        for _, number, line in hits[:HITS_OUT]:
            print(f"   :{number}: {snippet(line, words)}")
    return 0


def build_index(root: Path, docs: list[dict], folders: list[dict]) -> None:
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    cloud: dict[str, list[str]] = {}
    for doc in docs:
        for tag in doc["tags"]:
            cloud.setdefault(tag, []).append(doc["rel"])
    out = [
        "# Индекс know_how",
        "",
        f"Собран {now} командой `python kh.py index` — вручную не править. "
        f"Заметок: {len(docs)}, тегов: {len(cloud)}. Поиск: `python kh.py find \"<слова>\"`.",
        "",
        "## Папки",
        "",
    ]
    for folder in folders:
        tags = ", ".join(folder["tags"])
        out.append(f"- `{folder['dir']}/` — {folder['title'] or '⚑ нет названия'} · теги: {tags or '⚑ нет'}")
    out += ["", "## Облако тегов", ""]
    for tag in sorted(cloud, key=lambda name: (-len(cloud[name]), name)):
        out.append(f"- `{tag}` ({len(cloud[tag])}): " + ", ".join(f"`{rel}`" for rel in cloud[tag]))
    out += ["", "## Документы", ""]
    for doc in docs:
        out.append(f"- `{doc['rel']}` — {doc['title'] or '⚑ нет заголовка'} · fetched {doc['fetched'] or '—'}")
    (root / "INDEX.md").write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    print(f"INDEX.md собран: заметок {len(docs)}, тегов {len(cloud)}, папок {len(folders)}")


def check(docs: list[dict], folders: list[dict]) -> int:
    problems = 0
    for kind, items in (("папка", folders), ("заметка", docs)):
        for item in items:
            if not item["own"]:
                print(f"⚑ {kind} без тегов: {item['rel']}")
                problems += 1
            if kind == "заметка":
                if not item["title"]:
                    print(f"⚑ заметка без title: {item['rel']}")
                    problems += 1
                if not DATE_RE.match(item["fetched"]):
                    print(f"⚑ заметка без даты проверки (fetched): {item['rel']}")
                    problems += 1
    if not problems:
        print("Порядок: у всех заметок и папок есть теги, заголовки и даты проверки.")
    return 1 if problems else 0


def write(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def new(root: Path, folder: str, name: str, title: str, urls: list[str], tags: list[str]) -> None:
    today = dt.date.today().isoformat()
    target_dir = root / folder
    folder_doc = target_dir / FOLDER_DOC
    if not folder_doc.exists():
        write(folder_doc, [
            "---", f"title: Папка темы {folder}", f"fetched: {today}",
            f"tags: [{', '.join(tags)}]", "---", "", f"Папка темы `{folder}`.", "",
        ])
    path = target_dir / (name if name.endswith(".md") else name + ".md")
    if path.exists():
        sys.exit(f"уже есть: {path}")
    url_line = ", ".join(urls)
    write(path, [
        "---", f"title: {title}", f"url: {url_line}", f"fetched: {today}",
        f"tags: [{', '.join(tags)}]", "---", "",
        f"# {title}", "", f"Дата проверки: {today}.", "",
        "## Суть", "",
        "## Подтверждено (дословно, с указанием страницы)", "",
        "## Не подтверждено", "",
        "## Источники", *[f"- {url}" for url in urls], "",
    ])
    print(f"создано: {path} — заполнить, затем `python kh.py index`")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="kh", description="поиск и индекс по базе know_how")
    parser.add_argument("--root", help="папка базы (по умолчанию know_how рядом с aero-skills, иначе KNOW_HOW_ROOT)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_find = sub.add_parser("find", help="поиск: все слова должны встретиться в заметке")
    p_find.add_argument("words", nargs="+")
    p_find.add_argument("-n", type=int, default=DOCS_OUT, help="сколько заметок показывать")
    sub.add_parser("index", help="пересобрать INDEX.md")
    p_new = sub.add_parser("new", help="новая заметка с шапкой")
    p_new.add_argument("folder", help="папка темы внутри know_how")
    p_new.add_argument("name", help="имя файла, обычно ГГГГ-ММ-ДД_<тема>")
    p_new.add_argument("--title", required=True)
    p_new.add_argument("--url", action="append", default=[], help="URL источника, можно повторять")
    p_new.add_argument("--tags", required=True, help="теги через запятую")
    sub.add_parser("check", help="заметки без тегов, заголовков или даты проверки")
    args = parser.parse_args(argv)

    root = base(args.root)
    if not root.is_dir():
        sys.exit(f"нет папки базы: {root}")
    docs, folders = scan(root)
    if args.cmd == "find":
        return find(docs, args.words, args.n)
    if args.cmd == "index":
        build_index(root, docs, folders)
        return 0
    if args.cmd == "check":
        return check(docs, folders)
    tags = tagset(args.tags)
    if not tags:
        sys.exit("нужен хотя бы один тег: --tags a,b")
    new(root, args.folder, args.name, args.title, args.url, tags)
    return 0


if __name__ == "__main__":
    sys.exit(main())
