with listings as (
    select *, active_listings < {{ var('low_volume_listings') }} as is_low_volume
    from {{ ref('int_listings_checked') }}
    where reject_reason is null
),

-- Joined on the date, not with lag(): areas can skip months, and lag() would then
-- compare the wrong ones.
with_change as (
    select
        now.*,
        now.median_listing_price / month_ago.median_listing_price - 1 as price_mom,
        now.median_listing_price / year_ago.median_listing_price - 1 as price_yoy,
        now.active_listings / nullif(year_ago.active_listings, 0) - 1 as active_yoy
    from listings as now
    left join listings as month_ago
        on now.area_type = month_ago.area_type and now.area_id = month_ago.area_id
        and month_ago.month = now.month - interval 1 month
    left join listings as year_ago
        on now.area_type = year_ago.area_type and now.area_id = year_ago.area_id
        and year_ago.month = now.month - interval 1 year
),

-- Heat: how fast an area moves compared with the others of its type that month, 0 to 100.
-- The mean of three ranks: sells quickly, high share under contract, few price cuts.
heat as (
    select
        area_type,
        area_id,
        month,
        100 * (
            percent_rank() over (w order by median_days_on_market desc)
            + percent_rank() over (w order by pending_ratio)
            + percent_rank() over (w order by price_reduced_share desc)
        ) / 3 as heat_score
    from listings
    where not is_low_volume and area_type <> 'state'
        and median_days_on_market is not null
        and pending_ratio is not null
        and price_reduced_share is not null
    window w as (partition by area_type, month)
)

select
    c.area_type,
    c.area_id,
    c.month,
    c.median_listing_price::integer as median_listing_price,
    c.active_listings::integer as active_listings,
    c.new_listings::integer as new_listings,
    c.pending_listings::integer as pending_listings,
    c.price_reduced_listings::integer as price_reduced_listings,
    c.median_days_on_market::integer as median_days_on_market,
    c.price_reduced_share,
    c.pending_ratio,
    c.price_per_sqft::integer as price_per_sqft,
    c.median_sqft::integer as median_sqft,
    round(c.price_mom, 6) as price_mom,
    round(c.price_yoy, 6) as price_yoy,
    round(c.active_yoy, 6) as active_yoy,
    c.is_low_volume,
    round(heat.heat_score, 2) as heat_score
from with_change as c
left join heat using (area_type, area_id, month)
