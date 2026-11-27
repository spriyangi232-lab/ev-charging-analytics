-- Staging: type every column, turn 'NULL' strings into real NULLs, rename to
-- snake_case. No rows are removed here; filtering happens downstream with flags.
--
-- Timestamps: the source marks request_entry_time / expected_departure as UTC,
-- but they are local wall-clock times (arrivals peak at 07:00-09:00 and they
-- match the un-zoned start_charge column to the second). We keep the wall-clock
-- value and drop the misleading zone. All other timestamps are text.

with src as (
    select * from {{ source('raw', 'sessions') }}
)

select
    -- Hash of every source column. (15 pairs of rows differ only in
    -- controlled_duration, so a shorter key would collide; those near-duplicates
    -- are resolved in int_sessions_flagged.)
    md5(concat_ws('|', driverid, vehicle_model, request_entry_time, expected_departure,
                  station, start_date_time, end_date_time, start_charge, termin_charge,
                  controlled_duration, miles_requested, max_charge_power, kwh_requested,
                  energy_charged, cost_for_session, afterpaid))    as session_id,
    driverid::integer                                              as driver_id,
    nullif(trim(vehicle_model), 'NULL')                            as vehicle_model,
    trim(station)                                                  as station_id,
    timezone('UTC', request_entry_time)                            as requested_at,
    timezone('UTC', expected_departure)                            as expected_departure_at,
    try_strptime(nullif(start_date_time, 'NULL'), '%Y-%m-%d %H:%M:%S') as plugged_in_at,
    try_strptime(nullif(end_date_time,   'NULL'), '%Y-%m-%d %H:%M:%S') as unplugged_at,
    try_strptime(nullif(start_charge,    'NULL'), '%Y-%m-%d %H:%M:%S') as charge_started_at,
    try_strptime(nullif(termin_charge,   'NULL'), '%Y-%m-%d %H:%M:%S') as charge_ended_at,
    try_cast(nullif(controlled_duration, 'NULL') as double)        as controlled_hours,
    miles_requested::integer                                       as miles_requested,
    kwh_requested::double                                          as kwh_requested,
    try_cast(nullif(max_charge_power, 'NULL') as double)           as max_power_kw,
    try_cast(nullif(energy_charged,   'NULL') as double)           as energy_kwh,
    try_cast(nullif(cost_for_session, 'NULL') as double)           as cost_usd,
    afterpaid = 'True'                                             as is_paid,
    _source_file,
    _loaded_at
from src
