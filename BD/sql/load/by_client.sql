SELECT id,starts_at,ends_at,scooter_id,state
FROM bookings WHERE client_id=%(id)s
ORDER BY starts_at DESC,id DESC LIMIT %(size)s OFFSET %(skip)s
