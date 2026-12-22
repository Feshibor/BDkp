import argparse
from datetime import datetime
from pathlib import Path
from statistics import median

from app.db import SQL, ROOT
from scripts.setup_db import admin, migrate, temporary_db

TITLES = {"by_client":"История клиента", "by_scooter":"Журнал самоката",
          "dispatch":"Ближайшие выдачи", "write":"Запись 300 броней"}
REASONS = {
    "by_client": "Индекс по client_id хранит брони клиента в порядке выдачи. Чтение останавливается после первых 20 записей.",
    "by_scooter": "Поиск по scooter_id возвращает последние поездки без сортировки всей истории самоката.",
    "dispatch": "Частичный индекс содержит только ожидающие выдачи. Чтение начинается с нужного момента.",
}
REPEATS = 7


def read(key):
    return (SQL / "load" / (key+".sql")).read_text(encoding="utf-8")


def explain(db,key):
    args = {"id": 175 if key=="by_client" else 18, "size":20, "skip":0,
            "since": datetime.fromisoformat("2025-03-01T08:00:00+03:00")}
    plans = []
    for _ in range(REPEATS+1):
        with db.transaction(force_rollback=True):
            query = "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + read(key)
            plan = db.execute(query, args if key!="write" else None).fetchone()[0][0]
            plans.append(plan)
    plans = plans[1:]
    timings = [p["Execution Time"] for p in plans]
    result = next(p for p in plans if p["Execution Time"] == median(timings))
    return result


def describe(node):
    name = node["Node Type"] + (" ("+node["Index Name"]+")" if "Index Name" in node else "")
    items = [name]
    for child in node.get("Plans",[]):
        items.extend(describe(child))
    return items


def metrics(plan):
    root = plan["Plan"]
    return (plan["Execution Time"],root["Shared Hit Blocks"]+root["Shared Read Blocks"],
            " → ".join(describe(root)))


def run(size,out):
    if not 100000<=size<=5000000:
        raise ValueError("Размер набора от 100 000 до 5 000 000 броней")
    out.mkdir(exist_ok=True,parents=True)

    def populate(db):
        db.execute("SELECT set_config('virazh.size',%s,true)",(str(size),))
        db.execute(read("generate"))

    plans = {}
    with temporary_db() as name:
        migrate(name,limit=4,anchor="2025-02-01 12:00+03",before_rules=populate)
        with admin(name,autocommit=True) as db:
            db.execute("SET ROLE virazh_owner")
            db.execute("ANALYZE bookings")
            version = db.execute("SELECT version()").fetchone()[0]
            records = db.execute("SELECT count(*) FROM bookings").fetchone()[0]
            for stage in ("before","after"):
                if stage=="after":
                    migrate(name)
                for key in TITLES:
                    plan = explain(db,key)
                    plans[stage,key] = plan
                    print(stage,key,metrics(plan),flush=True)
            sizes = db.execute("""SELECT indexrelname,pg_relation_size(indexrelid) FROM pg_stat_user_indexes
                               WHERE schemaname='rental' AND indexrelname LIKE 'ix_%' ORDER BY 1""").fetchall()

    volume = format(records,",").replace(","," ")
    generated = format(size,",").replace(","," ")

    lines = [
        "# Сравнение планов PostgreSQL", "",
        f"{version}. Число броней в тестовой базе — {volume}, из них {generated} создал генератор.",
        "",
        f"Время в миллисекундах — медиана {REPEATS} запусков EXPLAIN (ANALYZE, BUFFERS) после одного прогрева. "
        "Планирование исключено. Обращения к буферам — сумма shared hit и read корневого узла. "
        "Кэш не очищался. Запросы чтения выбирают первые 20 строк, каждая пробная вставка откатывается.",
        "",
        "| Запрос | До, мс | После, мс | До / после | Буферы до | Буферы после |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    operators = [
        "", "## Планы до и после индексов из миграции 005", "",
        "| Запрос | До | После |",
        "|---|---|---|",
    ]
    notes = []
    for key, title in TITLES.items():
        first, last = plans["before",key], plans["after",key]
        before, hit1, path1 = metrics(first)
        after, hit2, path2 = metrics(last)
        ratio = f"{before/after:.2f}×" if after else "—"
        lines.append(f"| {title} | {before:.3f} | {after:.3f} | {ratio} | {hit1} | {hit2} |")
        operators.append(f"| {title} | {path1} | {path2} |")
        if key == "write":
            delta = (after / before - 1) * 100
            trigger_ms = sum(t["Time"] for t in last.get("Triggers", []))
            notes.append(f"**{title}.** Изменение времени вставки {delta:+.1f}%. "
                         "Каждая новая бронь попадает во все три B-tree. "
                         f"После индексации триггеры и проверки внешних ключей заняли {trigger_ms:.3f} мс. "
                         "На время записи также влияют прогрев кэша и сброс изменённых страниц.")
        else:
            scan = first["Plan"]
            while "Scan" not in scan["Node Type"] and scan.get("Plans"):
                scan = scan["Plans"][0]
            rows = scan["Actual Rows"] + scan.get("Rows Removed by Filter", 0)
            count = format(rows,",").replace(","," ")
            notes.append(f"**{title}.** До оптимизации на {scan['Node Type']} пришлось "
                         f"{scan['Actual Total Time']:.3f} мс. Число обработанных строк — {count}. {REASONS[key]}")
    lines += operators + ["", "## Основные затраты", "", "\n\n".join(notes), ""]
    lines += ["Дополнительное место в базе — " + ", ".join(
        f"`{index}` {size/1024:.0f} КиБ" for index,size in sizes) + ".", ""]
    (out/"performance.md").write_text("\n".join(lines), encoding="utf-8")


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--size",type=int,default=120000)
    parser.add_argument("--out",type=Path,default=ROOT/"results")
    args = parser.parse_args()
    run(args.size,args.out)
