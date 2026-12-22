from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from time import monotonic, sleep

import psycopg

from app.db import connect
from scripts.setup_db import admin, migrate, temporary_db

RESERVE = "SELECT reserve(%s,35,1,%s,60,ARRAY[1]) AS id"


def atomic_example(name):
    snapshot = """
        SELECT b.state, r.returned_at, p.amount, s.battery,
               (SELECT count(*) FROM repairs WHERE scooter_id=s.id AND closed_at IS NULL) AS repairs,
               (SELECT count(*) FROM audit_log WHERE entity='bookings' AND object_id=b.id) AS audit_rows
        FROM bookings b JOIN scooters s ON s.id=b.scooter_id JOIN rides r ON r.booking_id=b.id
        LEFT JOIN payments p ON p.booking_id=b.id WHERE b.id=%s"""
    with connect(name) as conn:
        key = conn.execute(RESERVE,(1,None)).fetchone()["id"]
        conn.execute("SELECT issue(%s)",(key,))
        conn.commit()
        before = conn.execute(snapshot,(key,)).fetchone()
        print("Выдача зафиксирована.",before)
        try:
            conn.execute("SELECT accept_return(%s,15,'card','X')",(key,))
        except psycopg.errors.CheckViolation as failure:
            print(f"Слишком короткое описание поломки. SQLSTATE {failure.sqlstate}. ROLLBACK.")
            conn.rollback()
        else:
            raise AssertionError("Ожидался отказ при создании ремонта")
        after = conn.execute(snapshot,(key,)).fetchone()
        print("Состояние после отката.",after)
        if before != after:
            raise AssertionError("После ошибки сохранились частичные изменения")
        conn.execute("SELECT accept_return(%s,15,'card','Прокол шины')",(key,))
        conn.commit()
        paid = conn.execute(snapshot,(key,)).fetchone()
        if paid["state"]!="done" or paid["repairs"]!=1 or not paid["amount"] or paid["battery"]!=15:
            raise AssertionError(paid)
        print("После исправления и COMMIT.",paid)


def naive_example(name):
    with admin(name) as a, admin(name) as b:
        a.execute("CREATE TABLE naive_slot(unit int,client int)")
        a.commit()
        for conn in (a,b):
            assert not conn.execute("SELECT FROM naive_slot WHERE unit=35").fetchone()
        a.execute("INSERT INTO naive_slot VALUES (35,1)")
        a.commit()
        b.execute("INSERT INTO naive_slot VALUES (35,2)")
        b.commit()
        count = a.execute("SELECT count(*) FROM naive_slot WHERE unit=35").fetchone()[0]
        if count != 2:
            raise AssertionError(count)
        print("Без защиты обе проверки увидели свободный самокат. Броней:", count)
        return count


def try_second(conn, client, start):
    try:
        conn.execute(RESERVE, (client, start))
        conn.commit()
        return "COMMIT"
    except psycopg.Error as error:
        conn.rollback()
        if error.sqlstate != "23P01":
            raise
        return error.sqlstate


def protected(name, start, first=1, rollback=False):
    second = 3-first
    with connect(name) as a, connect(name) as b, admin(name, autocommit=True) as observer:
        pid_a, pid_b = a.info.backend_pid,b.info.backend_pid
        a.execute(RESERVE,(first,start))
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(try_second,b,second,start)
            deadline = monotonic()+3
            while not observer.execute("SELECT %s=ANY(pg_blocking_pids(%s))", (pid_a,pid_b)).fetchone()[0]:
                if future.done() or monotonic()>deadline:
                    a.rollback()
                    raise AssertionError("Ожидание блокировки не зафиксировано")
                sleep(0.01)
            if rollback:
                a.rollback()
            else:
                a.commit()
            outcome = future.result(timeout=6)
        result = b.execute("""SELECT client_id FROM bookings WHERE scooter_id=35
                              AND starts_at=%s AND state='booked'""", (start,)).fetchall()
        expected = second if rollback else first
        if outcome != ("COMMIT" if rollback else "23P01") or result != [{"client_id":expected}]:
            raise AssertionError((outcome,result))
        print(f"PID {pid_a} (клиент {first}) удерживает строку, PID {pid_b} ждёт."
              f" Первый {'ROLLBACK' if rollback else 'COMMIT'}, второй {outcome}."
              f" Осталась одна бронь, клиент {expected}.")
        return outcome


def main():
    with temporary_db() as name:
        migrate(name)
        naive_example(name)
        start = datetime.now(timezone.utc)+timedelta(days=5)
        protected(name,start)
        protected(name,start+timedelta(hours=1),first=2)
        protected(name,start+timedelta(hours=2),rollback=True)
        atomic_example(name)


if __name__ == "__main__":
    main()
