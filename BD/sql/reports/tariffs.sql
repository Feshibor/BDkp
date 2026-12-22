SELECT t.name AS tariff,count(p.booking_id) AS trips,coalesce(sum(p.amount),0) AS revenue,
       round(avg(p.amount),2) AS avg_check,
       round(avg(extract(epoch FROM r.returned_at-r.started_at)/60),1) AS avg_minutes
FROM tariffs t LEFT JOIN bookings b ON b.tariff_id=t.id
LEFT JOIN payments p ON p.booking_id=b.id AND p.paid_at>=%(lo)s AND p.paid_at<%(hi)s
LEFT JOIN rides r ON r.booking_id=p.booking_id
GROUP BY t.id ORDER BY revenue DESC,t.id
