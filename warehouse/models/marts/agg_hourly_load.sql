-- Site load by clock hour. Each session's energy is spread evenly over the time
-- it was charging and allocated to the clock hours it overlaps, so the energy
-- in an hour equals the average kW the site drew in that hour.

with sessions as (
    select session_id, charge_started_at as s, charge_ended_at as e, energy_kwh, charge_hours
    from {{ ref('fct_charging_sessions') }}
    where charge_hours > 0
),

hours as (
    select session_id, s, e, energy_kwh, charge_hours,
           unnest(generate_series(date_trunc('hour', s), date_trunc('hour', e), interval 1 hour)) as hour_start
    from sessions
),

overlap as (
    select hour_start, session_id,
           date_diff('second', greatest(s, hour_start), least(e, hour_start + interval 1 hour)) / 3600.0
               as hours_in_bucket,
           energy_kwh / charge_hours as kw
    from hours
)

select
    hour_start,
    cast(hour_start as date)            as date_day,
    extract(hour from hour_start)::int  as hour_of_day,
    round(sum(kw * hours_in_bucket), 4) as energy_kwh,
    count(distinct session_id)          as sessions_charging
from overlap
where hours_in_bucket > 0
group by all
