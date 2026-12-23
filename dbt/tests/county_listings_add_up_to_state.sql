-- County active listings should sum to the state figure, give or take rounding upstream.
select s.month, s.active_listings as state_total, sum(c.active_listings) as county_total
from {{ ref('fct_listings_monthly') }} as s
inner join {{ ref('fct_listings_monthly') }} as c
    on s.month = c.month and c.area_type = 'county'
where s.area_type = 'state'
group by s.month, s.active_listings
having abs(county_total / state_total - 1) > 0.02
