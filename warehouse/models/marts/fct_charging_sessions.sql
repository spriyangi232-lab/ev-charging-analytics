-- Fact: one row per valid charging session (grain: driver x request time).
-- A session is kept when it is not a duplicate and has a meter reading.
-- Charge windows are observed or repaired (see charge_time_source).
select
    i.session_id,
    i.driver_id,
    i.station_id,
    i.session_date,
    i.era,
    i.is_paid,
    i.vehicle_model,
    coalesce(v.powertrain, 'Unknown')      as powertrain,
    i.requested_at,
    i.expected_departure_at,
    i.plugged_in_at,
    i.unplugged_at,
    i.charge_start_fixed                   as charge_started_at,
    i.charge_end_fixed                     as charge_ended_at,
    i.charge_time_source,
    extract(hour from i.requested_at)::int as request_hour,
    i.miles_requested,
    i.kwh_requested_clean                  as kwh_requested,
    i.energy_kwh,
    i.cost_usd,
    i.max_power_kw,
    i.avg_power_kw,
    i.charge_hours_fixed                   as charge_hours,
    i.controlled_hours,
    -- plug-in / plug-out times exist only after the switch to paid charging
    case when not i.dq_negative_plug_duration then i.plug_hours end            as plug_hours,
    case when not i.dq_negative_plug_duration then i.idle_hours end            as idle_hours,
    i.expected_stay_hours,
    case when not i.dq_negative_plug_duration then i.departure_error_hours end as departure_error_hours,
    i.request_minus_delivered_kwh,
    i.dq_zero_energy                       as is_zero_energy
from {{ ref('int_sessions_flagged') }} i
left join {{ ref('vehicle_models') }} v on v.vehicle_model = i.vehicle_model
where not i.dq_duplicate_request
  and not i.dq_missing_energy
