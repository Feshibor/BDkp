CREATE FUNCTION check_booking() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    unit scooters;
    plan tariffs;
BEGIN
    IF TG_OP='UPDATE' AND NEW.state<>OLD.state THEN
        IF NOT ((OLD.state='booked' AND NEW.state IN ('active','cancelled'))
                OR (OLD.state='active' AND NEW.state='done')) THEN
            RAISE EXCEPTION 'Недопустимый переход состояния брони';
        END IF;
        IF NEW.state='active' AND NOT EXISTS
            (SELECT 1 FROM rides WHERE booking_id=NEW.id AND returned_at IS NULL) THEN
            RAISE EXCEPTION 'Сначала необходимо оформить выдачу';
        ELSIF NEW.state='done' AND NOT EXISTS
            (SELECT 1 FROM payments WHERE booking_id=NEW.id) THEN
            RAISE EXCEPTION 'Нельзя закрыть поездку без платежа';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.state <> 'booked' THEN RAISE EXCEPTION 'Изменить можно только бронь до выдачи'; END IF;
    SELECT * INTO STRICT unit FROM scooters WHERE id=NEW.scooter_id FOR UPDATE;
    IF NOT unit.in_service OR EXISTS
        (SELECT FROM repairs WHERE scooter_id=unit.id AND closed_at IS NULL) THEN
        RAISE EXCEPTION 'Самокат выведен из проката или находится в ремонте';
    END IF;
    IF unit.battery<20 THEN RAISE EXCEPTION 'Перед бронированием зарядите самокат до 20%%'; END IF;
    PERFORM 1 FROM clients WHERE id=NEW.client_id AND enabled FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Клиент не найден или заблокирован'; END IF;
    IF NEW.starts_at < statement_timestamp()-interval '1 minute' OR NEW.ends_at <= statement_timestamp() THEN
        RAISE EXCEPTION 'Срок бронирования в прошлом';
    END IF;
    IF TG_OP='INSERT' THEN
        SELECT * INTO STRICT plan FROM tariffs WHERE id=NEW.tariff_id AND enabled FOR SHARE;
        NEW.start_price:=plan.start_price;
        NEW.minute_price:=plan.minute_price;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER booking_rules BEFORE INSERT OR UPDATE ON bookings
FOR EACH ROW EXECUTE FUNCTION check_booking();

CREATE FUNCTION guard_ride() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE b bookings; s scooters;
BEGIN
    SELECT * INTO STRICT b FROM bookings WHERE id=NEW.booking_id FOR UPDATE;
    SELECT * INTO STRICT s FROM scooters WHERE id=b.scooter_id FOR UPDATE;
    IF b.state<>'booked' OR NEW.started_at < b.starts_at OR NEW.started_at >= b.ends_at THEN
        RAISE EXCEPTION 'Выдача возможна только по действующей брони в её интервале';
    END IF;
    IF NOT s.in_service OR s.battery<20
       OR EXISTS (SELECT FROM repairs WHERE scooter_id=s.id AND closed_at IS NULL)
       OR EXISTS (SELECT FROM bookings WHERE scooter_id=s.id AND state='active') THEN
        RAISE EXCEPTION 'Самокат уже выдан, отключён, разряжен или ремонтируется';
    END IF;
    PERFORM 1 FROM clients WHERE id=b.client_id AND enabled FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Клиент заблокирован'; END IF;
    NEW.start_battery:=s.battery;
    RETURN NEW;
END $$;
CREATE TRIGGER ride_rules BEFORE INSERT ON rides FOR EACH ROW EXECUTE FUNCTION guard_ride();

CREATE FUNCTION guard_repair() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM scooters WHERE id=NEW.scooter_id FOR UPDATE;
    IF EXISTS (SELECT FROM bookings WHERE scooter_id=NEW.scooter_id AND state='active') THEN
        RAISE EXCEPTION 'Для начала ремонта нужно принять самокат';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER repair_rules BEFORE INSERT ON repairs FOR EACH ROW EXECUTE FUNCTION guard_repair();

CREATE FUNCTION guard_fleet_edit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT FROM bookings WHERE scooter_id=OLD.id AND state='active') THEN
        RAISE EXCEPTION 'Карточку самоката нельзя менять во время поездки';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER fleet_rules BEFORE UPDATE ON scooters FOR EACH ROW EXECUTE FUNCTION guard_fleet_edit();

CREATE FUNCTION audit_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,rental,pg_temp AS $$
BEGIN
    INSERT INTO audit_log(entity,object_id,operation,before_row,after_row)
    VALUES(TG_TABLE_NAME,coalesce(NEW.id,OLD.id),TG_OP,to_jsonb(OLD),to_jsonb(NEW));
    RETURN NULL;
END $$;
CREATE TRIGGER audit_bookings AFTER INSERT OR UPDATE OR DELETE ON bookings FOR EACH ROW EXECUTE FUNCTION audit_change();
CREATE TRIGGER audit_scooters AFTER INSERT OR UPDATE OR DELETE ON scooters FOR EACH ROW EXECUTE FUNCTION audit_change();
CREATE TRIGGER audit_repairs AFTER INSERT OR UPDATE OR DELETE ON repairs FOR EACH ROW EXECUTE FUNCTION audit_change();

CREATE FUNCTION reserve(p_client int,p_scooter int,p_tariff int,p_start timestamptz,p_minutes int,p_extras int[])
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,rental,pg_temp AS $$
DECLARE
    start_time timestamptz := coalesce(p_start,statement_timestamp());
    key_id bigint;
    option_id int;
    fee numeric;
BEGIN
    INSERT INTO bookings(client_id,scooter_id,tariff_id,starts_at,ends_at)
    VALUES(p_client,p_scooter,p_tariff,start_time,start_time+make_interval(mins=>p_minutes))
    RETURNING id INTO key_id;
    FOREACH option_id IN ARRAY p_extras LOOP
        SELECT price INTO STRICT fee FROM extras WHERE id=option_id AND enabled FOR SHARE;
        INSERT INTO booking_extras VALUES (key_id,option_id,fee);
    END LOOP;
    RETURN key_id;
EXCEPTION
    WHEN exclusion_violation THEN RAISE EXCEPTION USING ERRCODE='23P01', MESSAGE='Самокат уже забронирован на это время';
    WHEN no_data_found THEN RAISE EXCEPTION 'Самокат, тариф или услуга недоступны';
END $$;

CREATE FUNCTION reschedule(p_id bigint,p_start timestamptz,p_minutes int)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,rental,pg_temp AS $$
BEGIN
    UPDATE bookings SET starts_at=p_start,ends_at=p_start+make_interval(mins=>p_minutes)
    WHERE id=p_id AND state='booked';
    IF NOT FOUND THEN RAISE EXCEPTION 'Бронь отсутствует или уже обработана'; END IF;
    RETURN p_id;
END $$;

CREATE FUNCTION cancel_booking(p_id bigint) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,rental,pg_temp AS $$
BEGIN
    UPDATE bookings SET state='cancelled' WHERE id=p_id AND state='booked';
    IF NOT FOUND THEN RAISE EXCEPTION 'Бронь отсутствует или уже обработана'; END IF;
    RETURN p_id;
END $$;

CREATE FUNCTION issue(p_id bigint) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,rental,pg_temp AS $$
BEGIN
    INSERT INTO rides(booking_id,started_at) VALUES(p_id,clock_timestamp());
    UPDATE bookings SET state='active' WHERE id=p_id;
    RETURN p_id;
END $$;

CREATE FUNCTION ride_price(p_id bigint,p_at timestamptz)
RETURNS numeric LANGUAGE sql STABLE SET search_path=pg_catalog,rental,pg_temp AS $$
    SELECT b.start_price+b.minute_price*greatest(1,ceil(extract(epoch FROM (coalesce(r.returned_at,p_at)-r.started_at))/60))
        +coalesce((SELECT sum(price) FROM booking_extras WHERE booking_id=b.id),0)
    FROM bookings b JOIN rides r ON r.booking_id=b.id WHERE b.id=p_id
$$;

CREATE FUNCTION accept_return(p_id bigint,p_battery int,p_method text,p_issue text)
RETURNS numeric LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,rental,pg_temp AS $$
DECLARE unit_id int; ts timestamptz; total numeric;
BEGIN
    SELECT scooter_id INTO unit_id FROM bookings WHERE id=p_id AND state='active' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Нет открытой поездки для возврата'; END IF;
    PERFORM 1 FROM scooters WHERE id=unit_id FOR UPDATE;
    ts:=clock_timestamp();
    UPDATE rides SET returned_at=ts,end_battery=p_battery WHERE booking_id=p_id;
    total:=ride_price(p_id,ts);
    INSERT INTO payments(booking_id,paid_at,method,amount) VALUES(p_id,ts,p_method,total);
    UPDATE bookings SET state='done' WHERE id=p_id;
    UPDATE scooters SET battery=p_battery WHERE id=unit_id;
    IF nullif(btrim(p_issue),'') IS NOT NULL THEN
        INSERT INTO repairs(scooter_id,reason,opened_at) VALUES(unit_id,btrim(p_issue),ts);
    END IF;
    RETURN total;
END $$;

CREATE FUNCTION open_repair(p_unit int,p_reason text) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,rental,pg_temp AS $$
DECLARE result bigint;
BEGIN
    INSERT INTO repairs(scooter_id,reason) VALUES(p_unit,btrim(p_reason)) RETURNING id INTO result;
    RETURN result;
END $$;

CREATE FUNCTION close_repair(p_id bigint,p_cost numeric,p_battery int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,rental,pg_temp AS $$
DECLARE unit_id int;
BEGIN
    UPDATE repairs SET closed_at=clock_timestamp(),cost=p_cost WHERE id=p_id AND closed_at IS NULL
    RETURNING scooter_id INTO unit_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'Нет открытой заявки на ремонт'; END IF;
    UPDATE scooters SET battery=p_battery WHERE id=unit_id;
    RETURN p_id;
END $$;
