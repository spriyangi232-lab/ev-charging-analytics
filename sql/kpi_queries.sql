-- Business KPI queries over the marts. Each block starts with "-- name: <id>"
-- and is run by src/evca/analytics/kpis.py; results go to results/metrics.json.
-- Every query is plain DuckDB SQL and can be pasted into any SQL client
-- connected to data/warehouse/ev_charging.duckdb.

-- name: overview
select
    count(*)                              as sessions,
    count(distinct driver_id)             as drivers,
    count(distinct station_id)            as stations,
    round(sum(energy_kwh) / 1000, 1)      as energy_mwh,
    round(avg(energy_kwh), 2)             as avg_kwh_per_session,
    round(median(charge_hours), 2)        as median_charge_hours,
    min(session_date)                     as first_day,
    max(session_date)                     as last_day,
    round(avg(is_zero_energy::int), 4)    as share_zero_energy
from marts.fct_charging_sessions;

-- name: era_summary
-- Workday demand per era, using the full calendar so zero days count.
select
    d.era,
    count(*) filter (where d.is_workday)                                       as workdays,
    round(avg(d.sessions) filter (where d.is_workday), 1)                       as avg_sessions_per_workday,
    round(avg(d.energy_kwh) filter (where d.is_workday), 1)                     as avg_kwh_per_workday,
    round(avg(d.active_drivers) filter (where d.is_workday), 1)                 as avg_drivers_per_workday,
    round(max(d.peak_hour_kw), 1)                                               as max_hourly_kw,
    max(d.peak_concurrent_sessions)                                             as max_concurrent_sessions,
    round(sum(d.revenue_usd), 0)                                                as revenue_usd
from marts.agg_daily_site d
group by d.era
order by min(d.date_day);

-- name: session_behaviour_by_era
select
    era,
    count(*)                                        as sessions,
    round(avg(energy_kwh), 2)                       as avg_kwh,
    round(avg(kwh_requested), 2)                    as avg_kwh_requested,
    round(median(kwh_requested / nullif(energy_kwh, 0)), 2) as median_request_to_delivered_ratio,
    round(avg((kwh_requested > energy_kwh)::int), 3) as share_over_requested,
    round(avg(charge_hours), 2)                     as avg_charge_hours,
    round(avg(expected_stay_hours), 2)              as avg_expected_stay_hours
from marts.fct_charging_sessions
group by era
order by min(session_date);

-- name: idle_time_paid_era
-- Plug-in/plug-out times exist only once charging became paid. Idle time =
-- plugged in but no longer charging: the port is blocked for other drivers.
select
    count(*)                                             as sessions_with_plug_times,
    round(avg(plug_hours), 2)                            as avg_plug_hours,
    round(avg(charge_hours), 2)                          as avg_charge_hours,
    round(avg(idle_hours), 2)                            as avg_idle_hours,
    round(sum(idle_hours) / sum(plug_hours), 3)          as idle_share_of_plug_time,
    round(avg((idle_hours > 2)::int), 3)                 as share_idle_over_2h,
    round(sum(idle_hours))                               as total_idle_port_hours
from marts.fct_charging_sessions
where plug_hours is not null and plug_hours > 0;

-- name: departure_accuracy
-- How well do drivers predict when they will leave? (paid era only)
select
    count(*)                                                       as sessions,
    round(median(abs(departure_error_hours)), 2)                   as median_abs_error_hours,
    round(avg((abs(departure_error_hours) <= 0.5)::int), 3)        as share_within_30_min,
    round(avg((departure_error_hours < -0.5)::int), 3)             as share_left_early,
    round(avg((departure_error_hours > 0.5)::int), 3)              as share_left_late
from marts.fct_charging_sessions
where departure_error_hours is not null;

-- name: hourly_profile
-- Average site load (kW) by hour on workdays, filling hours with no charging as 0.
with grid as (
    select d.date_day, h.hour_of_day
    from marts.dim_date d
    cross join range(24) h(hour_of_day)
    where d.is_workday and d.era <> 'paid_covid'
)
select g.hour_of_day,
       round(avg(coalesce(l.energy_kwh, 0)), 2)          as avg_kw,
       round(avg(coalesce(l.sessions_charging, 0)), 2)   as avg_sessions_charging
from grid g
left join marts.agg_hourly_load l on l.date_day = g.date_day and l.hour_of_day = g.hour_of_day
group by g.hour_of_day
order by g.hour_of_day;

-- name: powertrain_mix
select powertrain,
       count(*)                       as sessions,
       count(distinct driver_id)      as drivers,
       round(avg(energy_kwh), 2)      as avg_kwh,
       round(avg(charge_hours), 2)    as avg_charge_hours
from marts.fct_charging_sessions
group by powertrain
order by sessions desc;

-- name: driver_concentration
-- What share of all energy goes to the heaviest 10% / 20% of drivers?
with d as (
    select driver_id, sum(energy_kwh) as kwh,
           ntile(10) over (order by sum(energy_kwh) desc) as decile
    from marts.fct_charging_sessions
    group by driver_id
)
select
    round(sum(kwh) filter (where decile = 1) / sum(kwh), 3)       as top10pct_energy_share,
    round(sum(kwh) filter (where decile <= 2) / sum(kwh), 3)      as top20pct_energy_share,
    count(*)                                                      as drivers
from d;

-- name: station_utilisation
select station_group,
       count(distinct station_id)               as ports,
       round(avg(charge_utilisation), 3)        as avg_monthly_utilisation,
       round(max(charge_utilisation), 3)        as max_monthly_utilisation,
       sum(sessions)                            as sessions
from marts.agg_station_monthly
where year_month < '2020-03'
group by station_group
order by avg_monthly_utilisation desc;

-- name: weather_effect
-- Workday sessions in cold vs mild weather, pre-COVID only.
select
    case when temp_mean_c < 0 then 'below 0C'
         when temp_mean_c < 10 then '0-10C'
         when temp_mean_c < 20 then '10-20C'
         else '20C+' end                                as temp_band,
    count(*)                                            as workdays,
    round(avg(sessions), 1)                             as avg_sessions,
    round(avg(avg_energy_kwh), 2)                       as avg_kwh_per_session,
    round(avg((snowfall_cm > 2)::int), 3)               as share_snow_days
from marts.agg_daily_site
where is_workday and era <> 'paid_covid'
group by temp_band
order by min(temp_mean_c);

-- name: weekday_pattern
select dow_name, iso_dow,
       round(avg(sessions), 1) as avg_sessions
from marts.agg_daily_site
where not is_holiday and era <> 'paid_covid'
group by dow_name, iso_dow
order by iso_dow;

-- name: monthly_trend
select year_month,
       sum(sessions)                    as sessions,
       round(sum(energy_kwh), 1)        as energy_kwh,
       round(avg(active_drivers) filter (where is_workday), 1) as avg_workday_drivers,
       any_value(era)                   as era
from marts.agg_daily_site
group by year_month
order by year_month;
