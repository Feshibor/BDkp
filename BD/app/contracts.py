from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class CollectionPage(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    size: int


class Id(BaseModel):
    id: int


class Client(Id):
    full_name: str
    phone: str
    email: str | None
    enabled: bool
    created_at: datetime


class Scooter(Id):
    code: str
    model_id: int
    battery: int
    in_service: bool


class Fleet(Scooter):
    model: str
    range_km: int
    status: str
    next_start: datetime | None


class Model(Id):
    name: str
    range_km: int


class Tariff(Id):
    name: str
    start_price: float
    minute_price: float
    enabled: bool


class Extra(Id):
    name: str
    price: float
    enabled: bool


class Booking(Id):
    client_id: int
    scooter_id: int
    tariff_id: int
    created_at: datetime
    starts_at: datetime
    ends_at: datetime
    state: str
    start_price: float
    minute_price: float
    full_name: str
    phone: str
    code: str
    model: str
    tariff: str
    started_at: datetime | None
    returned_at: datetime | None
    start_battery: int | None
    end_battery: int | None
    amount: float | None
    method: str | None
    current_total: float | None
    options: str | None
    overdue: bool


class Repair(Id):
    scooter_id: int
    reason: str
    opened_at: datetime
    closed_at: datetime | None
    cost: float | None
    code: str
    model: str
    status: str


class Audit(Id):
    entity: str
    operation: str
    happened_at: datetime
    actor: str
    tx: int
    object_id: int
    before_row: dict[str, Any] | None
    after_row: dict[str, Any] | None


class Receipt(BaseModel):
    amount: float


class Success(BaseModel):
    ok: bool


class ReportInfo(BaseModel):
    id: str
    name: str
    description: str


class Slot(Id):
    starts_at: datetime
    ends_at: datetime


class ClientTrip(Slot):
    scooter_id: int
    state: str


class ScooterTrip(Slot):
    client_id: int
    state: str


class QueueEntry(Slot):
    scooter_id: int
    client_id: int


class ImportErrorRow(BaseModel):
    line: int
    error: str


class Batch(BaseModel):
    inserted: int
    errors: list[ImportErrorRow]


class ReportPage(CollectionPage[dict[str,str | int | float | None]]):
    columns: list[str]


class Error(BaseModel):
    detail: str
    sqlstate: str | None = None


ITEMS = {"clients":Client, "scooters":Fleet, "models":Model, "tariffs":Tariff,
         "extras":Extra, "bookings":Booking, "repairs":Repair, "audit":Audit}
