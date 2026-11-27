-- The daily mart must account for every session in the fact table.
select
    (select sum(sessions) from {{ ref('agg_daily_site') }})   as daily_sessions,
    (select count(*) from {{ ref('fct_charging_sessions') }}) as fact_sessions
where daily_sessions <> fact_sessions
