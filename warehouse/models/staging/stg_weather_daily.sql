select
    weather_date::date            as weather_date,
    temperature_2m_max::double    as temp_max_c,
    temperature_2m_min::double    as temp_min_c,
    temperature_2m_mean::double   as temp_mean_c,
    precipitation_sum::double     as precipitation_mm,
    snowfall_sum::double          as snowfall_cm
from {{ source('raw', 'weather_daily') }}
