-- All areas in one table, each row marked with the reason to reject it, if any.
with listings as (
    select * from {{ ref('stg_listings_state') }}
    union all
    select * from {{ ref('stg_listings_county') }}
    union all
    select * from {{ ref('stg_listings_zip') }}
)

select
    *,
    case
        when month is null then 'unreadable month'
        when area_type = 'county' and not regexp_full_match(area_id, '06[0-9]{3}')
            then 'not a California county'
        when area_type = 'zip' and not regexp_full_match(area_id, '9[0-6][0-9]{3}')
            then 'not a California ZIP code'
        when has_bad_number then 'value is not a number'
        when median_listing_price is null or median_listing_price <= 0 then 'no price'
        when least(active_listings, new_listings, pending_listings, median_days_on_market) < 0
            then 'negative count'
        when row_number() over (partition by area_type, area_id, month) > 1 then 'duplicate'
    end as reject_reason
from listings
