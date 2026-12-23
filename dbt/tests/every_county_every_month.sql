-- All 58 counties, every month. A gap means the publisher dropped one or a filter broke.
select month, count(*) as counties
from {{ ref('fct_listings_monthly') }}
where area_type = 'county'
group by month
having counties <> 58
