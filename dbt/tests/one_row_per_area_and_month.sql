select area_type, area_id, month, count(*) as n
from {{ ref('fct_listings_monthly') }}
group by all
having n > 1
