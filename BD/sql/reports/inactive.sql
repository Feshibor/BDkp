SELECT c.full_name,c.phone,
       (SELECT max(r.started_at)::date FROM bookings b JOIN rides r ON r.booking_id=b.id
         WHERE b.client_id=c.id AND r.started_at<%(lo)s) AS last_visit
FROM clients c
WHERE c.enabled
  AND EXISTS (SELECT FROM bookings b JOIN rides r ON r.booking_id=b.id
              WHERE b.client_id=c.id AND r.started_at<%(lo)s)
  AND NOT EXISTS (SELECT FROM bookings b JOIN rides r ON r.booking_id=b.id
                  WHERE b.client_id=c.id AND r.started_at>=%(lo)s AND r.started_at<%(hi)s)
ORDER BY last_visit DESC,c.id
