CREATE INDEX ix_client_history ON bookings(client_id, starts_at DESC, id DESC);
CREATE INDEX ix_unit_history ON bookings(scooter_id, starts_at DESC, id DESC);
CREATE INDEX ix_dispatch ON bookings(starts_at,id) WHERE state='booked';
