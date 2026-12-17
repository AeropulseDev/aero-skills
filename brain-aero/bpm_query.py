"""Выборки из снимка BPMSoft (bpm.db) для brain-aero. Только чтение.

Снимок — временная SQLite из diag-выгрузки (см. aeroassist/diag/bpm_export):
по одной таблице на сущность BPMSoft + _manifest/_screens. Этот инструмент
даёт brain'у уметь доставать из снимка выборки (списки, значения справочников,
связки через JOIN) и сохранять их в CSV — без обращения к живой BPM.

Поиск базы (первый подошедший):
  --db PATH | env BRAIN_BPM_DB | ключ "bpm_db" в brain.config.json рядом
  со скриптом | новейший ../../BPMSOFT/export/*/bpm.db |
  новейший ../../aeroassist/diag/out/bpm_export/*/bpm.db (легаси).

Команды:
  tables [--search SUBSTR]
  describe TABLE [--sample N]
  sql "SELECT ..." [--csv PATH] [--limit N]     (preview печатается всегда)
  export --from TABLE --select a,b [--where "SQL-фрагмент"] [--order COL]
         [--limit N] --csv PATH
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
IDENT_RE = re.compile(r"^[A-Za-z0-9_]+$")


def locate_db(explicit: str | None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("BRAIN_BPM_DB")
    if env:
        candidates.append(Path(env))
    cfg = HERE / "brain.config.json"
    if cfg.exists():
        try:
            conf = json.loads(cfg.read_text(encoding="utf-8"))
            if conf.get("bpm_db"):
                p = Path(str(conf["bpm_db"]))
                candidates.append(p if p.is_absolute() else (HERE / p))
        except (ValueError, OSError):
            pass
    for glob_root in (
        HERE.parent.parent / "BPMSOFT" / "export",
        HERE.parent.parent / "aeroassist" / "diag" / "out" / "bpm_export",
    ):
        if glob_root.exists():
            found = sorted(glob_root.glob("*/bpm.db"), key=lambda p: p.stat().st_mtime, reverse=True)
            candidates.extend(found)
    for c in candidates:
        if c.exists():
            return c
    tried = "; ".join(str(c) for c in candidates) or "(нет кандидатов)"
    raise SystemExit(
        f"снимок bpm.db не найден. Проверено: {tried}. "
        "Задайте --db, env BRAIN_BPM_DB или ключ bpm_db в brain.config.json."
    )


def connect(db: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.execute("PRAGMA query_only = ON")
    return con


def qident(name: str) -> str:
    if not IDENT_RE.match(name or ""):
        raise SystemExit(f"некорректное имя: {name!r} (разрешены только [A-Za-z0-9_])")
    return '"' + name + '"'


def table_names(con: sqlite3.Connection) -> list[str]:
    return [
        r[0]
        for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]


def cmd_tables(con: sqlite3.Connection, search: str) -> int:
    counts: dict[str, int] = {}
    if "_manifest" in table_names(con):
        for entity, rows in con.execute("SELECT entity, rows_dumped FROM _manifest"):
            if isinstance(rows, int):
                counts[entity] = rows
    for name in table_names(con):
        if search and search.lower() not in name.lower():
            continue
        if name not in counts and not name.startswith("_"):
            try:
                counts[name] = con.execute(f"SELECT COUNT(*) FROM {qident(name)}").fetchone()[0]
            except sqlite3.Error:
                counts[name] = -1
        print(f"{name}\t{counts.get(name, '')}")
    return 0


def cmd_describe(con: sqlite3.Connection, table: str, sample: int) -> int:
    if table not in table_names(con):
        raise SystemExit(f"таблицы нет в снимке: {table}")
    cols = con.execute(f"PRAGMA table_info({qident(table)})").fetchall()
    total = con.execute(f"SELECT COUNT(*) FROM {qident(table)}").fetchone()[0]
    print(f"{table}: строк {total}")
    for cid, name, ctype, *_ in cols:
        print(f"  {name} ({ctype or 'тип не указан'})")
    if sample > 0:
        print(f"--- первые {sample} строк ---")
        cur = con.execute(f"SELECT * FROM {qident(table)} LIMIT ?", (sample,))
        headers = [d[0] for d in cur.description]
        print(" | ".join(headers))
        for row in cur.fetchall():
            print(" | ".join("" if v is None else str(v)[:60] for v in row))
    return 0


def run_query(con: sqlite3.Connection, sql: str, limit: int | None) -> tuple[list[str], list[tuple]]:
    stripped = sql.strip().rstrip(";").strip()
    if not re.match(r"(?is)^(select|with)\b", stripped):
        raise SystemExit("разрешены только SELECT/WITH (снимок — read-only)")
    without_literals = re.sub(r"'(?:[^']|'')*'", "''", stripped)
    if ";" in without_literals:
        raise SystemExit("несколько операторов запрещены: уберите ';' внутри запроса")
    if limit is not None and limit >= 0:
        stripped = f"SELECT * FROM ({stripped}) LIMIT {int(limit)}"
    cur = con.execute(stripped)
    headers = [d[0] for d in cur.description]
    return headers, cur.fetchall()


def write_csv(path: Path, headers: list[str], rows: list[tuple]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(headers)
        w.writerows(["" if v is None else v for v in row] for row in rows)


def preview(headers: list[str], rows: list[tuple], n: int = 20) -> None:
    print(" | ".join(headers))
    for row in rows[:n]:
        print(" | ".join("" if v is None else str(v)[:60] for v in row))
    if len(rows) > n:
        print(f"… ещё {len(rows) - n} строк (показано {n})")


def cmd_sql(con: sqlite3.Connection, args) -> int:
    # --limit ограничивает только превью; CSV пишется по запросу полностью.
    headers, rows = run_query(con, args.sql, None)
    preview(headers, rows, n=args.limit if args.limit is not None else 20)
    if args.csv:
        write_csv(Path(args.csv), headers, rows)
        print(f"csv: {args.csv} ({len(rows)} строк)")
    else:
        print(f"всего строк: {len(rows)}")
    return 0


def cmd_export(con: sqlite3.Connection, args) -> int:
    table = qident(args.from_table)
    if args.select.strip() == "*":
        select_sql = "*"
    else:
        select_sql = ", ".join(qident(c.strip()) for c in args.select.split(","))
    sql = f"SELECT {select_sql} FROM {table}"
    if args.where:
        sql += f" WHERE {args.where}"
    if args.order:
        sql += f" ORDER BY {qident(args.order)}"
    headers, rows = run_query(con, sql, args.limit)
    preview(headers, rows)
    write_csv(Path(args.csv), headers, rows)
    print(f"csv: {args.csv} ({len(rows)} строк)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Выборки из снимка BPMSoft (bpm.db), только чтение")
    ap.add_argument("--db", default=None, help="путь к bpm.db (иначе env/конфиг/новейший снимок)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_t = sub.add_parser("tables", help="таблицы снимка и число строк")
    p_t.add_argument("--search", default="")

    p_d = sub.add_parser("describe", help="колонки таблицы")
    p_d.add_argument("table")
    p_d.add_argument("--sample", type=int, default=0)

    p_s = sub.add_parser("sql", help="произвольный SELECT (превью + опционально CSV)")
    p_s.add_argument("sql")
    p_s.add_argument("--csv", default=None)
    p_s.add_argument("--limit", type=int, default=None, help="строк в превью (CSV — полностью)")

    p_e = sub.add_parser("export", help="выборка из одной таблицы в CSV")
    p_e.add_argument("--from", dest="from_table", required=True)
    p_e.add_argument("--select", default="*")
    p_e.add_argument("--where", default="")
    p_e.add_argument("--order", default="")
    p_e.add_argument("--limit", type=int, default=None)
    p_e.add_argument("--csv", required=True)

    args = ap.parse_args()
    db = locate_db(args.db)
    print(f"# снимок: {db}", file=sys.stderr)
    con = connect(db)
    try:
        if args.cmd == "tables":
            return cmd_tables(con, args.search)
        if args.cmd == "describe":
            return cmd_describe(con, args.table, args.sample)
        if args.cmd == "sql":
            return cmd_sql(con, args)
        if args.cmd == "export":
            return cmd_export(con, args)
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
