from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Key = Annotated[int, Field(gt=0, le=2147483647)]
Name = Annotated[str, Field(min_length=2, max_length=70)]
Price = Annotated[Decimal, Field(ge=0, le=100000, decimal_places=2)]
Battery = Annotated[int, Field(ge=0, le=100)]
Duration = Annotated[int, Field(ge=5, le=720)]


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Client(Form):
    model_config = ConfigDict(json_schema_extra={"example":{
        "full_name":"Иван Петров","phone":"+70008888123","email":"petrov@example.org","enabled":True}})
    full_name: str = Field(min_length=2, max_length=100)
    phone: str = Field(pattern=r"^\+7[0-9]{10}$")
    email: str | None = Field(default=None, max_length=150, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    enabled: bool = True


class Model(Form):
    model_config = ConfigDict(json_schema_extra={"example":{"name":"Ninebot Max G2","range_km":70}})
    name: Name
    range_km: int = Field(ge=1, le=300)


class Scooter(Form):
    model_config = ConfigDict(json_schema_extra={"example":{
        "code":"VR-037","model_id":1,"battery":90,"in_service":True}})
    code: str = Field(pattern=r"^[A-Z0-9-]{3,16}$")
    model_id: Key
    battery: Battery
    in_service: bool = True


class Tariff(Form):
    model_config = ConfigDict(json_schema_extra={"example":{
        "name":"Вечерний","start_price":39,"minute_price":5.5,"enabled":True}})
    name: Name
    start_price: Price
    minute_price: Decimal = Field(gt=0, le=9999, decimal_places=2)
    enabled: bool = True


class Extra(Form):
    model_config = ConfigDict(json_schema_extra={"example":{"name":"Наколенники","price":80,"enabled":True}})
    name: Name
    price: Price
    enabled: bool = True


class Reservation(Form):
    model_config = ConfigDict(json_schema_extra={"example":{
        "client_id":1,"scooter_id":35,"tariff_id":1,"minutes":60,"extra_ids":[1]}})
    client_id: Key = Field(description="Номер активного клиента")
    scooter_id: Key = Field(description="Числовой id самоката из GET /api/scooters")
    tariff_id: Key = Field(description="Номер доступного тарифа")
    starts_at: AwareDatetime | None = Field(None, description="ISO 8601 с часовым поясом. Пропуск означает сейчас.")
    minutes: Duration = Field(description="Плановая продолжительность проката в минутах")
    extra_ids: list[Key] = Field(default_factory=list, max_length=30, description="Номера услуг из GET /api/extras")


class Shift(Form):
    model_config = ConfigDict(json_schema_extra={"example":{
        "starts_at":(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(timespec="minutes"),"minutes":45}})
    starts_at: AwareDatetime = Field(description="Новое время с часовым поясом")
    minutes: Duration


class Return(Form):
    battery: Battery = Field(description="Остаток заряда в процентах")
    method: Literal["card", "cash", "sbp"] = Field(description="Карта, наличные или СБП")
    issue: str | None = Field(None, min_length=3, max_length=300, description="Описание поломки для новой заявки")


class Repair(Form):
    model_config = ConfigDict(json_schema_extra={"example":{"scooter_id":34,"reason":"Проверка тормозов"}})
    scooter_id: Key
    reason: str = Field(min_length=3, max_length=300)


class Completion(Form):
    model_config = ConfigDict(json_schema_extra={"example":{"cost":550,"battery":90}})
    cost: Decimal = Field(ge=0, le=99999999, decimal_places=2)
    battery: Battery
