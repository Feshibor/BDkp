SELECT extract(hour FROM starts_at)::int AS hour,count(*) AS requests,
       count(*) FILTER (WHERE state='cancelled') AS cancelled,
       count(*) FILTER (WHERE state IN ('active','done')) AS issued,
       round(100.0*count(*) FILTER (WHERE state='cancelled')/count(*),1) AS cancel_rate
FROM bookings WHERE starts_at>=%(lo)s AND starts_at<%(hi)s GROUP BY 1 ORDER BY 1
