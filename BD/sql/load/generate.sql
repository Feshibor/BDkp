CREATE TEMP TABLE load_data ON COMMIT DROP AS
WITH numbered AS (
    SELECT i,1+(i*37)%216 AS client_id,1+i%34 AS scooter_id,
           CASE WHEN i%97=0 THEN 'booked' WHEN i%11=0 THEN 'cancelled' ELSE 'done' END AS state
    FROM generate_series(1,current_setting('virazh.size')::int) i
)
SELECT *, CASE WHEN state='booked'
               THEN timestamptz '2025-03-01 08:00+03'+(i/97)*interval '30 minutes'
               ELSE timestamptz '2024-09-01 21:00+03'-(i/34)*interval '90 minutes' END AS ts
FROM numbered;

INSERT INTO bookings(client_id,scooter_id,tariff_id,created_at,starts_at,ends_at,state,start_price,minute_price)
SELECT client_id,scooter_id,1,ts-interval '15 minutes',ts,ts+interval '60 minutes',state,49,6
FROM load_data ORDER BY i;

INSERT INTO rides(booking_id,started_at,start_battery,returned_at,end_battery)
SELECT id,starts_at,90,ends_at,54 FROM bookings b
WHERE state='done' AND NOT EXISTS (SELECT FROM rides r WHERE r.booking_id=b.id);
INSERT INTO payments(booking_id,paid_at,method,amount)
SELECT booking_id,returned_at,'card',409 FROM rides r
WHERE returned_at IS NOT NULL AND NOT EXISTS (SELECT FROM payments p WHERE p.booking_id=r.booking_id)
