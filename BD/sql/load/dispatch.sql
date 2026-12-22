SELECT id,starts_at,ends_at,scooter_id,client_id
FROM bookings WHERE state='booked' AND starts_at>=%(since)s
ORDER BY starts_at,id LIMIT %(size)s OFFSET %(skip)s
