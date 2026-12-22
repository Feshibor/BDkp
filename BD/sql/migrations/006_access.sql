REVOKE ALL ON ALL TABLES IN SCHEMA rental FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA rental FROM PUBLIC;
GRANT USAGE ON SCHEMA rental TO virazh_app;
GRANT SELECT ON clients,models,scooters,tariffs,extras,bookings,booking_extras,rides,payments,
    repairs,v_fleet,v_bookings,mv_daily,audit_log TO virazh_app;

GRANT DELETE ON clients,models,scooters,tariffs,extras TO virazh_app;
GRANT INSERT (full_name,phone,email,enabled), UPDATE (full_name,phone,email,enabled) ON clients TO virazh_app;
GRANT INSERT (name,range_km), UPDATE (name,range_km) ON models TO virazh_app;
GRANT INSERT (name,start_price,minute_price,enabled), UPDATE (name,start_price,minute_price,enabled)
    ON tariffs TO virazh_app;
GRANT INSERT (name,price,enabled), UPDATE (name,price,enabled) ON extras TO virazh_app;
GRANT INSERT (code,model_id,battery,in_service), UPDATE (code,model_id,battery,in_service)
    ON scooters TO virazh_app;
GRANT EXECUTE ON FUNCTION reserve,issue,accept_return,cancel_booking,reschedule,
    open_repair,close_repair,refresh_daily,ride_price TO virazh_app;
