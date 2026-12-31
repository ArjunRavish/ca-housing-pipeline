-- Each year needs all 58 counties once, or the state total would be too low or too high.
select year, count(*) as n, count(distinct area_id) as counties
from {{ ref('fct_building_permits_yearly') }}
where area_type = 'county'
group by year
having n <> 58 or counties <> 58
