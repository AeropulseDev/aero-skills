#!/usr/bin/env python3
"""kh — индекс и поиск по базе know_how (проверенное из внешних источников).

Только stdlib. База — Markdown-заметки с шапкой:

    ---
    title: Заголовок одной строкой
    url: https://…   (несколько — через запятую)
    fetched: ГГГГ-ММ-ДД
    tags: [тег1, тег2]
    ---

Теги папки лежат в её `_folder.md` и наследуются всеми заметками внутри.

    python kh.py find "<слова…>"                                  все слова в заметке (регистр не важен; фраза режется по пробелам)
    python kh.py index                                             пересобрать INDEX.md — облако тегов и ключевые слова
    python kh.py new <папка> <файл> --title … --url … --tags a,b    новая заметка с шапкой
    python kh.py check                                             заметки без шапки или тегов, не дошедшие теги папки

INDEX.md — отчёт для глаз, find его не читает: при каждом запросе перечитывает заметки.
Поиск по смыслу (окончания, синонимы, эмбеддинги) — brain: `brain.py find "<слова>" --kind know`.
Корень базы — know_how рядом с aero-skills; иначе --root или KNOW_HOW_ROOT.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import math
import os
import re
import sys
from pathlib import Path

ROOT_SKIP = {"README.md", "INDEX.md"}
FOLDER_DOC = "_folder.md"
LINE = 200
DOCS_OUT = 12
HITS_OUT = 8
KEYWORDS = 18
ID_WEIGHT = 1.8      # идентификаторы в `…` и сайты-источники — как в индексе мануалов
HEADING_WEIGHT = 1.6  # слова заголовков
WORD_WEIGHT = 1.0    # слова от двух вхождений
WEIGHTS = (ID_WEIGHT, ID_WEIGHT, HEADING_WEIGHT, WORD_WEIGHT)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё0-9_]{3,}")
ID_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_./-]{2,40})`")
SITE_RE = re.compile(r"https?://([A-Za-z0-9.-]+)")
STOP = set("это для при что как или все его она они так там тут если есть быть может нужно после перед через также только между когда чтобы этот эта эти которые который которая своей своих файл файлы функция функции строк строки будет были было ещё еще чем где без уже нет под над про один одна два три".split())
STOP |= set("суть подтверждено дословно указанием страницы источник источники заметка заметки".split())
STOP |= set("https docs sources print import datetime deps headers params true false none".split())   # служебные слова и обрывки кода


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
    for folder in folders:
        folder["tags"] = list(folder["own"])
    for doc in docs:
        tags = list(doc["own"])
        for folder in folders:
            if folder["dir"] == "." or doc["dir"] == folder["dir"] or doc["dir"].startswith(folder["dir"] + "/"):
                tags += [tag for tag in folder["own"] if tag not in tags]
        doc["tags"] = tags
    return docs, folders


def keyword_features(text: str) -> list[collections.Counter]:
    """Идентификаторы в `…`, сайты-источники, слова заголовков и слова заметки (без стоп-слов)."""
    lines = text.splitlines()
    headings = collections.Counter(
        word.lower() for line in lines if re.match(r"^#{1,6}\s", line)
        for word in WORD_RE.findall(line) if word.lower() not in STOP)
    return [
        collections.Counter(match.lower() for match in ID_RE.findall(text)),
        collections.Counter(match.lower() for match in SITE_RE.findall(text)),
        headings,
        collections.Counter(word.lower() for word in WORD_RE.findall(text) if word.lower() not in STOP),
    ]


def keyword_index(docs: list[dict]) -> dict[str, list[str]]:
    """Ключевые слова каждой заметки по TF-IDF, как в индексе мануалов (manuals/build_index.py):
    редкость слова считается по всем заметкам базы; теги заметки не повторяет."""
    features = {doc["rel"]: keyword_features("\n".join(doc["lines"][doc["skip"]:])) for doc in docs}
    frequency: collections.Counter = collections.Counter()
    for groups in features.values():
        frequency.update(set().union(*(set(group) for group in groups)))
    result = {}
    for doc in docs:
        ranked = {}
        for weight, terms in zip(WEIGHTS, features[doc["rel"]]):
            for term, times in terms.items():
                if times < 2 and weight == WORD_WEIGHT:
                    continue
                score = weight * (math.log((len(docs) + 1) / (frequency[term] + 1)) + 1.0) * (1.0 + math.log(times))
                ranked[term] = max(ranked.get(term, 0.0), score)
        result[doc["rel"]] = [term for term in sorted(ranked, key=lambda term: (-ranked[term], term))
                              if term not in doc["tags"]][:KEYWORDS]
    return result


def snippet(line: str, words: list[str]) -> str:
    line = line.strip()
    if len(line) <= LINE:
        return line
    low = line.lower()
    pos = min((low.find(word) for word in words if word in low), default=0)
    start = max(0, pos - LINE // 4)
    return ("…" if start else "") + line[start:start + LINE] + "…"


def find(docs: list[dict], words: list[str], limit: int) -> int:
    words = list(dict.fromkeys(word.lower() for arg in words for word in re.split(r"[\s,;]+", arg.strip()) if word))
    if not words:
        print("Нет слов для поиска.")
        return 1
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
    keywords = keyword_index(docs)
    cloud: dict[str, list[str]] = {}
    for doc in docs:
        for tag in doc["tags"]:
            cloud.setdefault(tag, []).append(doc["rel"])
    out = [
        "# Индекс know_how",
        "",
        f"Собран {now} командой `python kh.py index` — вручную не править. "
        f"Заметок: {len(docs)}, тегов: {len(cloud)}, ключевых слов: {sum(len(items) for items in keywords.values())}. "
        "Поиск по смыслу: `brain.py find \"<слова>\" --kind know`; по словам: `python kh.py find \"<слова>\"`.",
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
        out.append(f"- `{doc['rel']}` — {doc['title'] or '⚑ нет заголовка'} · fetched {doc['fetched'] or '—'} · "
                   f"теги: {', '.join(doc['tags']) or '⚑ нет'}")
        if keywords[doc["rel"]]:
            out.append(f"  - ключевые слова: {', '.join(keywords[doc['rel']])}")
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
    for doc in docs:
        # Отдельный от scan() обход: теги папок собираются здесь заново, из `own`.
        expected = set(doc["own"])
        for folder in folders:
            if folder["dir"] == "." or doc["dir"] == folder["dir"] or doc["dir"].startswith(folder["dir"] + "/"):
                expected.update(folder["own"])
        if set(doc["tags"]) != expected:
            print(f"⚑ теги папок не дошли до заметки: {doc['rel']}")
            problems += 1
    if not problems:
        print("Порядок: у всех заметок и папок есть теги, заголовки и даты проверки; теги папок наследуются.")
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
    print(f"создано: {path} — заполнить, затем `python kh.py index` и `brain.py build`")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="kh", description="индекс и поиск по базе know_how")
    parser.add_argument("--root", help="папка базы (по умолчанию know_how рядом с aero-skills, иначе KNOW_HOW_ROOT)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_find = sub.add_parser("find", help="поиск: все слова должны встретиться в заметке (фраза в кавычках режется по пробелам)")
    p_find.add_argument("words", nargs="+")
    p_find.add_argument("-n", type=int, default=DOCS_OUT, help="сколько заметок показывать")
    sub.add_parser("index", help="пересобрать INDEX.md — облако тегов и ключевые слова")
    p_new = sub.add_parser("new", help="новая заметка с шапкой")
    p_new.add_argument("folder", help="папка темы внутри know_how")
    p_new.add_argument("name", help="имя файла, обычно ГГГГ-ММ-ДД_<тема>")
    p_new.add_argument("--title", required=True)
    p_new.add_argument("--url", action="append", default=[], help="URL источника, можно повторять")
    p_new.add_argument("--tags", required=True, help="теги через запятую")
    sub.add_parser("check", help="заметки без тегов, заголовков или даты проверки; не дошедшие теги папок")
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
