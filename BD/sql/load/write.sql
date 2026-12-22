INSERT INTO bookings(client_id,scooter_id,tariff_id,starts_at,ends_at)
SELECT 1,35,1,ts,ts+interval '20 min'
FROM (SELECT now()+interval '30 days'+i*interval '30 min' AS ts FROM generate_series(1,300) i) slots
