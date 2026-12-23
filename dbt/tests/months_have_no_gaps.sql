select month
from (
    select month, lag(month) over (order by month) as previous
    from (select distinct month from {{ ref('fct_listings_monthly') }} where area_type = 'state')
)
where previous <> month - interval 1 month
