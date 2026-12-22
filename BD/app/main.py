import csv
import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import psycopg
from fastapi import Body, HTTPException, Path, Query
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi_offline import FastAPIOffline
from pydantic import AwareDatetime

from app import contracts as out, models
from app.db import ROOT, SQL, connect
from app.importer import import_clients
from app.reports import REPORTS, Report, report

MOSCOW = ZoneInfo("Europe/Moscow")
app = FastAPIOffline(
    title="Пункт проката самокатов",
    version="1.0.0",
    redoc_url=None,
    description=(
        "Откройте **POST /api/bookings** и нажмите **Try it out → Execute**. "
        "Подставьте полученный **id** в поле **item_id** при выдаче и возврате.\n\n"
        "Время передавайте с часовым поясом. Отчёты используют московские даты. Все суммы в рублях."
    ),
    openapi_tags=[
        {"name":"Аренда", "description":"Бронирование, выдача, возврат и оплата"},
        {"name":"Ремонт", "description":"Приём и возврат самоката в парк"},
        {"name":"Самокаты"}, {"name":"Клиенты"}, {"name":"Модели"},
        {"name":"Тарифы"}, {"name":"Услуги"}, {"name":"Отчёты"}, {"name":"Аудит"},
    ],
    swagger_ui_parameters={"defaultModelsExpandDepth":0, "validatorUrl":None},
    responses={code: {"description": message, "model": out.Error}
               for code, message in [(404, "Нет записи"), (409, "Конфликт данных"),
                                     (422, "Ошибка ввода"), (503, "База недоступна")]},
)
Page = Annotated[int, Query(ge=1, le=1_000_000, description="Номер страницы")]
Size = Annotated[int, Query(ge=1, le=100, description="Записей на странице")]
BookingId = Annotated[int, Path(gt=0, description="Номер брони из ответа POST /api/bookings")]
RepairId = Annotated[int, Path(gt=0, description="Номер заявки из GET /api/repairs или POST /api/repairs")]
logger = logging.getLogger("uvicorn.error")


@app.get("/", include_in_schema=False)
def index():
    return RedirectResponse("/docs")


@app.exception_handler(RequestValidationError)
async def input_error(_, exc):
    labels = {"full_name":"ФИО", "phone":"телефон в формате +7 и 10 цифр", "code":"код самоката",
              "starts_at":"время начала с часовым поясом", "email":"почта", "minutes":"срок от 5 до 720 минут",
              "battery":"заряд от 0 до 100%", "issue":"описание поломки", "cost":"сумма ремонта",
              "reason":"причина", "method":"способ оплаты", "name":"название"}
    fields = [str(x["loc"][-1]) for x in exc.errors() if x["loc"]]
    return JSONResponse({"detail":"Проверьте ввод — " + ", ".join(labels.get(k,k) for k in fields)}, 422)


@app.exception_handler(psycopg.Error)
async def database_error(_, exc):
    state = exc.sqlstate
    if state == "P0001":
        code, message = 409, exc.diag.message_primary
    elif state == "P0002":
        code, message = 404, "Запись не найдена"
    elif state == "23503":
        code, message = 409, "Запись используется или указан несуществующий объект"
    elif state == "23505":
        code, message = 409, {
            "one_open_repair":"Ремонт уже открыт", "one_active_ride":"Самокат уже выдан",
            "clients_phone_key":"Этот телефон уже зарегистрирован", "ux_client_email":"Эта почта уже зарегистрирована",
            "scooters_code_key":"Код самоката занят",
        }.get(exc.diag.constraint_name, "Такая запись уже существует")
    elif state == "23P01":
        code, message = 409, "Самокат уже забронирован на это время"
    elif state in ("40001","40P01","55P03"):
        code, message = 409, "Конфликт операций. Обновите список и повторите действие."
    elif state and state[:2] in ("22","23"):
        code, message = 422, "Значения не удовлетворяют ограничениям базы"
    elif isinstance(exc, psycopg.OperationalError):
        code, message = 503, "Не удалось связаться с базой данных"
    else:
        logger.error("Ошибка PostgreSQL, SQLSTATE %s", state)
        code, message = 500, "Ошибка выполнения запроса"
    return JSONResponse({"detail":message, "sqlstate":state}, code)


@app.get("/health", include_in_schema=False)
def health() -> dict[str,bool]:
    with connect() as db:
        db.execute("SELECT id FROM v_fleet LIMIT 1")
    return {"ok": True}


@dataclass(frozen=True)
class Collection:
    title: str
    source: str
    search: str
    sorts: str
    status: str | None = None
    form: type | None = None


COLLECTIONS = {
    "clients": Collection("Клиенты","clients","full_name phone email","id full_name phone created_at","enabled",models.Client),
    "scooters": Collection("Самокаты","v_fleet","code model","id code model battery next_start","status",models.Scooter),
    "models": Collection("Модели","models","name","id name range_km",None,models.Model),
    "tariffs": Collection("Тарифы","tariffs","name","id name start_price minute_price","enabled",models.Tariff),
    "extras": Collection("Услуги","extras","name","id name price","enabled",models.Extra),
    "bookings": Collection("Аренда","v_bookings","full_name phone code tariff id","id starts_at ends_at full_name code current_total","state"),
    "repairs": Collection("Ремонт","(SELECT r.*,s.code,m.name AS model, CASE WHEN closed_at IS NULL THEN 'open' ELSE 'closed' END AS status FROM repairs r JOIN scooters s ON r.scooter_id=s.id JOIN models m ON m.id=s.model_id) AS data",
                          "reason code model","id opened_at closed_at cost code","status"),
    "audit": Collection("Аудит","audit_log","entity operation object_id","id happened_at entity object_id","entity"),
}


FILTERS = {
    "enabled": ("true", "false"),
    "bookings": ("booked", "active", "done", "cancelled"),
    "scooters": ("free", "booked", "active", "low", "repair", "offline"),
    "repairs": ("open", "closed"),
    "audit": ("bookings", "scooters", "repairs"),
}


def register(key, spec):
    url = "/api/" + key
    group = [spec.title]
    result = out.ITEMS[key]
    saved = out.Scooter if key=="scooters" else result
    Sort = Literal[tuple(spec.sorts.split())]
    Status = Literal[FILTERS.get(key, FILTERS["enabled"])] if spec.status else str
    RecordId = Annotated[int, Path(gt=0, description="Значение id из списка «"+spec.title+"»")]

    @app.get(url, tags=group, summary="Список с поиском, фильтром и сортировкой", operation_id=key+"_list",
             response_model=out.CollectionPage[result])
    def list_items(page: Page=1, size: Size=20,
                   q: str=Query("",max_length=100,description="Поиск по полям " + spec.search.replace(" ", ", ")),
                   status: Status=Query(None, include_in_schema=bool(spec.status),
                                        description="Раздел журнала" if key=="audit" else "Фильтр по состоянию"),
                   sort: Sort=Query("id",description="Поле сортировки"),
                   order: Literal["asc","desc"]=Query("desc",description="asc по возрастанию, desc по убыванию")):
        if status and not spec.status:
            raise HTTPException(422, "Фильтр состояния не поддерживается")
        clauses, params = [], {}
        if q.strip():
            clauses.append("(" + " OR ".join(f'{f}::text COLLATE "ru-RU-x-icu" ILIKE %(q)s'
                                               for f in spec.search.split()) + ")")
            params["q"] = "%" + q.strip().replace("\\","\\\\").replace("%",r"\%").replace("_",r"\_") + "%"
        if status:
            clauses.append(f"{spec.status}::text = %(status)s")
            params["status"] = status
        source = spec.source + (" WHERE " + " AND ".join(clauses) if clauses else "")
        params.update(limit=size, skip=(page-1)*size)
        with connect() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            total = db.execute(f"SELECT count(*) AS n FROM {source}",params).fetchone()["n"]
            order_field = sort + (' COLLATE "ru-RU-x-icu"' if sort in ("full_name","name","model") else "")
            rows = db.execute(f"SELECT * FROM {source} ORDER BY {order_field} {order} NULLS LAST,id "
                              "LIMIT %(limit)s OFFSET %(skip)s", params).fetchall()
        return dict(total=total,page=page,size=size,items=rows)

    @app.get(url+"/{item_id}", tags=group, summary="Карточка по номеру", operation_id=key+"_get", response_model=result)
    def get_item(item_id:RecordId):
        with connect() as db:
            row = db.execute(f"SELECT * FROM {spec.source} WHERE id=%s", (item_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Запись не найдена")
        return row

    if not spec.form:
        return

    @app.post(url, tags=group, status_code=201, summary="Создать запись", operation_id=key+"_add", response_model=saved)
    def create(data: spec.form):
        fields = data.model_dump()
        cols = ", ".join(fields)
        placeholders = ", ".join(["%s"]*len(fields))
        with connect() as db:
            return db.execute(f"INSERT INTO {key} ({cols}) VALUES ({placeholders}) RETURNING *",
                              list(fields.values())).fetchone()

    @app.put(url+"/{item_id}", tags=group, summary="Сохранить карточку", operation_id=key+"_edit", response_model=saved)
    def edit(item_id:RecordId, data: spec.form):
        fields = data.model_dump()
        columns = ", ".join(f"{field}=%s" for field in fields)
        with connect() as db:
            row = db.execute(f"UPDATE {key} SET {columns} WHERE id=%s RETURNING *",
                             [*fields.values(),item_id]).fetchone()
            if not row:
                raise HTTPException(404,"Запись не найдена")
            return row

    @app.delete(url+"/{item_id}", tags=group, summary="Удалить неиспользуемую запись",operation_id=key+"_delete", response_model=out.Id)
    def delete(item_id:RecordId):
        with connect() as db:
            if not db.execute(f"DELETE FROM {key} WHERE id=%s", (item_id,)).rowcount:
                raise HTTPException(404,"Запись не найдена")
            return {"id":item_id}


def operation(query, *args):
    with connect() as db:
        return db.execute(query,args).fetchone()


@app.post("/api/bookings", status_code=201, tags=["Аренда"], summary="Забронировать самокат",
          description="На исходных данных пример создаёт бронь VR-035 с услугой «Шлем». "
                      "При пропуске starts_at бронь начинается сейчас. Повторный заказ на тот же интервал вернёт 409.",
          response_description="Номер новой брони")
def reserve(data: models.Reservation) -> out.Id:
    return operation("SELECT reserve(%s,%s,%s,%s,%s,%s::int[]) AS id", data.client_id,
                     data.scooter_id,data.tariff_id,data.starts_at,data.minutes,data.extra_ids)


@app.post("/api/bookings/{item_id}/issue", tags=["Аренда"], summary="Выдать самокат",
          description="Выдача в пределах интервала брони. Минимальный заряд 20%.")
def issue(item_id: BookingId) -> out.Id:
    return operation("SELECT issue(%s) AS id",item_id)


@app.post("/api/bookings/{item_id}/return", tags=["Аренда"], summary="Принять возврат и зарегистрировать платёж",
          description="Стоимость включает старт, начатые минуты и услуги. "
                      "Описание поломки в поле issue автоматически открывает ремонт.",
          response_description="Итоговая сумма в рублях")
def finish(item_id: BookingId, data: Annotated[models.Return, Body(openapi_examples={
    "normal": {"summary":"Исправный самокат", "value":{"battery":70,"method":"card"}},
    "damaged": {"summary":"Возврат с ремонтом", "value":{"battery":15,"method":"sbp","issue":"Прокол шины"}},
})]) -> out.Receipt:
    return operation("SELECT accept_return(%s,%s,%s,%s) AS amount",item_id,data.battery,data.method,data.issue)


for resource, collection in COLLECTIONS.items():
    register(resource, collection)


@app.put("/api/bookings/{item_id}", tags=["Аренда"], summary="Перенести бронь до выдачи",
         description="Укажите новое начало в будущем и длительность. При пересечении с другой бронью вернётся 409.")
def shift(item_id: BookingId, data:models.Shift) -> out.Id:
    return operation("SELECT reschedule(%s,%s,%s) AS id",item_id,data.starts_at,data.minutes)


@app.delete("/api/bookings/{item_id}", tags=["Аренда"], summary="Отменить бронь с сохранением истории")
def cancel(item_id: BookingId) -> out.Id:
    return operation("SELECT cancel_booking(%s) AS id",item_id)


@app.post("/api/repairs", status_code=201, tags=["Ремонт"], summary="Открыть ремонт",
          description="Если ремонт уже открыт при возврате, найдите его через GET /api/repairs с фильтром open.")
def repair(data:models.Repair) -> out.Id:
    return operation("SELECT open_repair(%s,%s) AS id",data.scooter_id,data.reason)


@app.post("/api/repairs/{item_id}/close", tags=["Ремонт"], summary="Завершить ремонт и указать заряд")
def complete(item_id: RepairId, data:models.Completion) -> out.Id:
    return operation("SELECT close_repair(%s,%s,%s) AS id",item_id,data.cost,data.battery)


@app.post("/api/import/clients", tags=["Клиенты"], summary="Загрузить клиентов из CSV",
          description="Вставьте CSV с заголовком в кодировке UTF-8. До 5 000 строк клиентов. "
                      "Корректные строки сохраняются, для остальных возвращается номер и причина отказа.")
def upload(content: Annotated[str, Body(media_type="text/csv",max_length=2_000_000,
        openapi_examples={"csv":{"summary":"Пакет с двумя ошибками",
        "value":(ROOT/"data/clients.csv").read_text(encoding="utf-8")}})]) -> out.Batch:
    try:
        with connect() as db, db.transaction():
            return import_clients(db,content)
    except (ValueError,csv.Error) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/reports", tags=["Отчёты"], summary="Посмотреть названия и параметры отчётов")
def report_catalog() -> list[out.ReportInfo]:
    return [{"id":k, "name":v[0], "description":v[1]} for k,v in REPORTS.items()]


@app.post("/api/reports/daily/refresh", tags=["Отчёты"], summary="Обновить материализованную сводку выручки",
          description="Выполните после новых платежей перед построением отчёта daily.")
def refresh() -> out.Success:
    operation("SELECT refresh_daily()")
    return {"ok": True}


@app.get("/api/reports/{key}", tags=["Отчёты"], summary="Сформировать отчёт за период",
         description="Обе даты входят в период. Без дат берутся последние 30 дней.\n\n"+
                     "\n".join(f"- **{k}** — {v[0]}" for k,v in REPORTS.items()))
def analytics(key:Report,
              start:date | None=Query(None, description="Начало периода, ГГГГ-ММ-ДД"),
              end:date | None=Query(None, description="Конец периода, ГГГГ-ММ-ДД"),
              page:Page=1, size:Size=25) -> out.ReportPage:
    end = end or datetime.now(MOSCOW).date()
    start = start or date.fromordinal(max(1, end.toordinal()-29))
    with connect() as db:
        return jsonable_encoder(report(db,key.value,start,end,page,size))


def lookup(name, args, page, size):
    query = (SQL / "load" / (name+".sql")).read_text(encoding="utf-8")
    with connect() as db:
        return db.execute(query,{**args,"size":size,"skip":(page-1)*size}).fetchall()


@app.get("/api/clients/{item_id}/history", tags=["Клиенты"], summary="История аренды клиента")
def client_history(item_id:Annotated[int,Path(gt=0,description="Номер клиента")],
                   page:Page=1, size:Size=20) -> list[out.ClientTrip]:
    return lookup("by_client",{"id":item_id},page,size)


@app.get("/api/scooters/{item_id}/history", tags=["Самокаты"], summary="История аренды самоката")
def scooter_history(item_id:Annotated[int,Path(gt=0,description="Номер самоката")],
                    page:Page=1, size:Size=20) -> list[out.ScooterTrip]:
    return lookup("by_scooter",{"id":item_id},page,size)


@app.get("/api/dispatch",tags=["Аренда"],summary="Ближайшие выдачи")
def queue(since:AwareDatetime | None=Query(None,description="Показывать с указанного момента. По умолчанию с текущего времени."),
          page:Page=1, size:Size=20) -> list[out.QueueEntry]:
    return lookup("dispatch",{"since":since or datetime.now(MOSCOW)},page,size)
