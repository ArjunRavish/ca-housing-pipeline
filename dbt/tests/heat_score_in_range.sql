select * from {{ ref('fct_listings_monthly') }}
where heat_score not between 0 and 100 or (is_low_volume and heat_score is not null)
