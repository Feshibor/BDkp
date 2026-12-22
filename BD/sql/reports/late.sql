SELECT b.id AS booking,s.code,c.full_name,c.phone,b.ends_at,
       r.returned_at,ceil(extract(epoch FROM coalesce(r.returned_at,now())-b.ends_at)/60)::int AS late_minutes
FROM bookings b JOIN clients c ON c.id=b.client_id JOIN scooters s ON s.id=b.scooter_id
JOIN rides r ON r.booking_id=b.id
WHERE b.ends_at>=%(lo)s AND b.ends_at<%(hi)s AND coalesce(r.returned_at,now())>b.ends_at
ORDER BY late_minutes DESC,b.id
