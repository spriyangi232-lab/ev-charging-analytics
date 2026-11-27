-- One row per calendar day of the study period, with calendar attributes,
-- federal holidays and weather. Built from a generated spine so days with zero
-- sessions still exist (needed for honest daily averages and for forecasting).

with spine as (
    select cast(d as date) as date_day
    from generate_series(date '{{ var("data_start") }}', date '{{ var("data_end") }}', interval 1 day) t(d)
)

select
    s.date_day,
    extract(year from s.date_day)::int                          as year,
    extract(month from s.date_day)::int                         as month,
    strftime(s.date_day, '%Y-%m')                               as year_month,
    date_trunc('week', s.date_day)::date                        as week_start,
    isodow(s.date_day)                                          as iso_dow,
    strftime(s.date_day, '%a')                                  as dow_name,
    isodow(s.date_day) in (6, 7)                                as is_weekend,
    h.holiday_date is not null                                  as is_holiday,
    h.holiday_name,
    isodow(s.date_day) not in (6, 7) and h.holiday_date is null as is_workday,
    case
        when s.date_day < date '{{ var("paid_start") }}'  then 'free'
        when s.date_day < date '{{ var("covid_start") }}' then 'paid_pre_covid'
        else 'paid_covid'
    end                                                         as era,
    w.temp_mean_c, w.temp_max_c, w.temp_min_c, w.precipitation_mm, w.snowfall_cm
from spine s
left join {{ ref('stg_holidays') }} h on h.holiday_date = s.date_day
left join {{ ref('stg_weather_daily') }} w on w.weather_date = s.date_day
