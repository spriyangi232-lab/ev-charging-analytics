-- Chargers. The source uses two naming schemes:
--   01A..18B  -> 18 dual-port pedestals (ports A and B), grouped as PED
--   LVxx-nn   -> numbered ports in groups LV11, LV21, LV22, ...
with stations as (
    select station_id,
           min(session_date) as first_session_date,
           max(session_date) as last_session_date,
           count(*)          as sessions
    from {{ ref('fct_charging_sessions') }}
    group by station_id
)

select
    station_id,
    case when station_id like 'LV%' then split_part(station_id, '-', 1) else 'PED' end as station_group,
    case when station_id like 'LV%' then 'LV ports' else 'Dual-port pedestals' end      as station_family,
    first_session_date,
    last_session_date,
    sessions
from stations
