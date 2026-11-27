-- Intermediate: derive durations and behavioural measures, assign each session
-- to a pricing/COVID era, and raise data-quality flags. Every source row stays
-- here with its flags so the quality report can count exactly what was dropped.
--
-- Charge timing repair. The meter reading (energy_kwh) is reliable, but in the
-- free era 56% of charge start/end times are rounded to 15 minutes, which makes
-- short sessions imply 10-99 kW on 7 kW Level-2 ports, and some end before they
-- start. Instead of dropping those sessions (and their energy) we keep the
-- observed start and rebuild the end as start + energy / power, using the
-- port's recorded max power, or the median observed power when that is missing.
-- charge_time_source records which rule was used for each row.

with s as (
    select * from {{ ref('stg_charging_sessions') }}
),

ranked as (
    -- Some requests share driver + request time (near-identical rows). Keep the
    -- one that delivered the most energy (ties broken by session_id so the
    -- result is stable) and flag the others as duplicates.
    select *,
        row_number() over (
            partition by driver_id, requested_at
            order by energy_kwh desc nulls last, session_id
        ) as dup_rank,
        date_diff('second', charge_started_at, charge_ended_at) / 3600.0 as observed_charge_hours
    from s
),

timing as (
    select *,
        observed_charge_hours > 0
            and observed_charge_hours <= 24
            and energy_kwh / observed_charge_hours <= {{ var('max_site_power_kw') }}
            as has_valid_observed_timing
    from ranked
),

median_power as (
    select median(energy_kwh / observed_charge_hours) as kw
    from timing
    where has_valid_observed_timing and energy_kwh > 0
),

repaired as (
    select t.*,
        case
            when t.has_valid_observed_timing then 'observed'
            when t.max_power_kw > 0.5 then 'imputed_max_power'
            else 'imputed_median_power'
        end as charge_time_source,
        coalesce(t.charge_started_at, t.requested_at) as charge_start_fixed,
        case
            when t.has_valid_observed_timing then t.observed_charge_hours
            when t.energy_kwh is null then null
            when t.max_power_kw > 0.5 then t.energy_kwh / t.max_power_kw
            else t.energy_kwh / m.kw
        end as charge_hours_fixed
    from timing t
    cross join median_power m
),

derived as (
    select
        *,
        cast(requested_at as date)                                         as session_date,
        charge_start_fixed + to_microseconds(cast(charge_hours_fixed * 3600e6 as bigint)) as charge_end_fixed,
        date_diff('second', plugged_in_at, unplugged_at) / 3600.0          as plug_hours,
        date_diff('second', requested_at, expected_departure_at) / 3600.0  as expected_stay_hours,
        date_diff('second', expected_departure_at, unplugged_at) / 3600.0  as departure_error_hours,
        case when kwh_requested > 0 then kwh_requested end                 as kwh_requested_clean,
        case
            when not is_paid then 'free'
            when cast(requested_at as date) < date '{{ var("covid_start") }}' then 'paid_pre_covid'
            else 'paid_covid'
        end                                                                as era
    from repaired
)

select
    *,
    case when has_valid_observed_timing then energy_kwh / observed_charge_hours end as avg_power_kw,
    greatest(plug_hours - charge_hours_fixed, 0)                            as idle_hours,
    kwh_requested_clean - energy_kwh                                        as request_minus_delivered_kwh,

    -- data-quality flags (true = problem). Only the first two exclude a row
    -- from the fact table; the rest are repaired or simply reported.
    dup_rank > 1                                                            as dq_duplicate_request,
    energy_kwh is null                                                      as dq_missing_energy,
    charge_started_at is null or charge_ended_at is null                    as dq_missing_charge_times,
    coalesce(observed_charge_hours < 0, false)                              as dq_negative_charge_duration,
    coalesce(observed_charge_hours > 24, false)                             as dq_charge_over_24h,
    coalesce(energy_kwh / nullif(observed_charge_hours, 0) > {{ var('max_site_power_kw') }}, false)
                                                                            as dq_power_above_site_max,
    coalesce(not is_paid and minute(charge_started_at) % 15 = 0 and second(charge_started_at) = 0, false)
                                                                            as dq_rounded_charge_time,
    kwh_requested <= 0                                                      as dq_nonpositive_request,
    coalesce(plug_hours < 0, false)                                         as dq_negative_plug_duration,
    coalesce(energy_kwh = 0, false)                                         as dq_zero_energy
from derived
