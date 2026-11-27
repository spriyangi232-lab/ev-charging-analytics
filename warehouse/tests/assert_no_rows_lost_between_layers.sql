-- Staging and intermediate must keep every raw row (cleaning only flags rows).
select
    (select count(*) from {{ source('raw', 'sessions') }})            as raw_rows,
    (select count(*) from {{ ref('stg_charging_sessions') }})         as stg_rows,
    (select count(*) from {{ ref('int_sessions_flagged') }})          as int_rows
where raw_rows <> stg_rows or stg_rows <> int_rows
