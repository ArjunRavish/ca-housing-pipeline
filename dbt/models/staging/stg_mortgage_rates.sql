-- Freddie Mac publishes weekly; the marts are monthly.
select
    date_trunc('month', observation_date::date)::date as month,
    avg(try_cast(rate_pct as double)) as mortgage_rate_pct
from {{ source('raw', 'mortgage_rates') }}
where try_cast(rate_pct as double) is not null
group by 1
