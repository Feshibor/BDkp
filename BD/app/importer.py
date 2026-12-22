import csv
from io import StringIO

import psycopg
from pydantic import ValidationError

from app.models import Client

FIELDS = ["full_name", "phone", "email", "enabled"]


def import_clients(db, content):
    reader = csv.DictReader(StringIO(content.lstrip("\ufeff")), strict=True)
    if reader.fieldnames != FIELDS:
        raise ValueError("Ожидается заголовок " + ",".join(FIELDS))
    result = {"inserted": 0, "errors": []}
    for line, row in enumerate(reader, 2):
        if line > 5001:
            raise ValueError("В одном файле допускается до 5000 строк")
        try:
            if None in row or None in row.values():
                raise ValueError("Неверное количество полей")
            row["email"] = row["email"].strip() or None
            client = Client.model_validate(row)
            with db.transaction():
                db.execute("""INSERT INTO clients(full_name,phone,email,enabled)
                              VALUES (%(full_name)s,%(phone)s,%(email)s,%(enabled)s)""", client.model_dump())
            result["inserted"] += 1
            continue
        except ValidationError as exc:
            message = "Проверьте поля " + ", ".join(str(e["loc"][0]) for e in exc.errors())
        except psycopg.errors.UniqueViolation:
            message = "Телефон или почта уже зарегистрированы"
        except psycopg.IntegrityError:
            message = "Нарушено ограничение целостности"
        except ValueError as exc:
            message = str(exc)
        result["errors"].append({"line": line, "error": message})
    return result
