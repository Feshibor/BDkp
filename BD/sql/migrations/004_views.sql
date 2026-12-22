CREATE VIEW v_fleet AS
SELECT s.*,m.name AS model,m.range_km,
       CASE WHEN NOT s.in_service THEN 'offline'
            WHEN EXISTS (SELECT FROM repairs r WHERE r.scooter_id=s.id AND r.closed_at IS NULL) THEN 'repair'
            WHEN EXISTS (SELECT FROM bookings b WHERE b.scooter_id=s.id AND b.state='active') THEN 'active'
            WHEN s.battery<20 THEN 'low'
            WHEN EXISTS (SELECT FROM bookings b WHERE b.scooter_id=s.id AND b.state='booked'
                         AND b.starts_at<=now() AND now()<b.ends_at) THEN 'booked'
            ELSE 'free' END AS status,
       (SELECT min(starts_at) FROM bookings b WHERE b.scooter_id=s.id AND b.state='booked'
          AND b.starts_at>now()) AS next_start
FROM scooters s JOIN models m ON m.id=s.model_id;

CREATE VIEW v_bookings AS
SELECT b.*,c.full_name,c.phone,s.code,m.name AS model,t.name AS tariff,
       r.started_at,r.returned_at,r.start_battery,r.end_battery,p.amount,p.method,
       CASE WHEN b.state='active' THEN ride_price(b.id,now()) ELSE p.amount END AS current_total,
       (SELECT string_agg(e.name,', ' ORDER BY e.id)
          FROM booking_extras be JOIN extras e ON e.id=be.extra_id WHERE be.booking_id=b.id) AS options,
       b.ends_at<=now() AND b.state IN ('active','booked') AS overdue
FROM bookings b JOIN clients c ON b.client_id=c.id
JOIN scooters s ON s.id=b.scooter_id JOIN models m ON m.id=s.model_id
JOIN tariffs t ON t.id=b.tariff_id LEFT JOIN rides r ON r.booking_id=b.id
LEFT JOIN payments p ON p.booking_id=b.id;

CREATE MATERIALIZED VIEW mv_daily AS
SELECT (paid_at AT TIME ZONE 'Europe/Moscow')::date AS day,
       count(*) AS rides,sum(amount) AS revenue
FROM payments GROUP BY 1;
CREATE UNIQUE INDEX ux_daily ON mv_daily(day);

CREATE FUNCTION refresh_daily() RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,rental,pg_temp AS $$
BEGIN
    REFRESH MATERIALIZED VIEW CONCURRENTLY mv_daily;
END $$;
