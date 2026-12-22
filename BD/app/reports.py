from datetime import date, timedelta
from enum import Enum

from fastapi import HTTPException

from app.db import SQL

REPORTS = {
    "daily": ("Выручка по дням", "День платежа. Обновите сводку после новых возвратов."),
    "fleet": ("Доходность парка", "Выручка за вычетом ремонтов, закрытых в выбранном периоде."),
    "clients": ("Постоянные клиенты", "Клиенты с двумя и более оплаченными поездками за период."),
    "inactive": ("Клиенты без поездок", "Катались до начала периода и не вернулись в выбранные даты."),
    "demand": ("Спрос по часам", "По плановому началу аренды, по московскому времени."),
    "tariffs": ("Тарифы", "Оплаченные поездки, включая стоимость дополнительных услуг."),
    "extras": ("Дополнительные услуги", "Продажи по цене, зафиксированной в момент бронирования."),
    "repairs": ("Затраты на ремонт", "По дате обращения. Среднее время считается по закрытым заявкам."),
    "late": ("Поздние возвраты", "По плановой дате возврата. Включены текущие просрочки."),
}
Report = Enum("Report", {key: key for key in REPORTS}, type=str)
QUERIES = {key: (SQL / "reports" / (key + ".sql")).read_text(encoding="utf-8").strip() for key in REPORTS}


def report(db, key, start: date, end: date, page=1, size=25):
    if start > end or (end - start).days > 365 or end == date.max:
        raise HTTPException(422, "Проверьте даты. Можно выбрать от 1 до 366 дней.")
    query = QUERIES[key]
    args = {"lo": start, "hi": end + timedelta(days=1), "limit": size, "skip": (page-1)*size}
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    total = db.execute("SELECT count(*) AS n FROM (" + query + ") AS results", args).fetchone()["n"]
    cur = db.execute(query + " LIMIT %(limit)s OFFSET %(skip)s", args)
    return dict(items=cur.fetchall(), columns=[c.name for c in cur.description],
                total=total, page=page, size=size)
