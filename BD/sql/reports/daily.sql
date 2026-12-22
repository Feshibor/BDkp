WITH calendar AS (
    SELECT generate_series(%(lo)s::date, %(hi)s::date-1, interval '1 day')::date AS day
), series AS (
    SELECT c.day, coalesce(v.rides,0) AS trips, coalesce(v.revenue,0) AS revenue
    FROM calendar c LEFT JOIN mv_daily v USING(day)
), changes AS (
    SELECT *, revenue - lag(revenue) OVER (ORDER BY day) AS delta,
           sum(revenue) OVER (ORDER BY day ROWS UNBOUNDED PRECEDING) AS running,
           round(avg(revenue) OVER (ORDER BY day ROWS BETWEEN 6 PRECEDING AND CURRENT ROW),2) AS moving_avg
    FROM series
)
SELECT day,trips,revenue,delta,running,moving_avg FROM changes ORDER BY day
