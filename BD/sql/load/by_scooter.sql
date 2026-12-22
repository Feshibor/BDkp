SELECT id,starts_at,ends_at,client_id,state
FROM bookings WHERE scooter_id=%(id)s
ORDER BY starts_at DESC,id DESC LIMIT %(size)s OFFSET %(skip)s
