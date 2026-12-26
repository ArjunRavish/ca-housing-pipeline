-- What the median listing costs per month, and the income that takes.
-- Income is the latest Census 5-year estimate, held constant across months, so changes over
-- time come from prices and mortgage rates only.
with priced as (
    select
        l.area_type,
        l.area_id,
        l.month,
        l.median_listing_price,
        r.mortgage_rate_pct,
        {{ monthly_payment('l.median_listing_price', 'r.mortgage_rate_pct') }} as payment,
        a.median_household_income,
        a.income_is_capped,
        rents.monthly_rent
    from {{ ref('fct_listings_monthly') }} as l
    inner join {{ ref('stg_mortgage_rates') }} as r using (month)
    inner join {{ ref('dim_area') }} as a using (area_type, area_id)
    left join {{ ref('stg_rents') }} as rents using (area_type, area_id, month)
)

select
    area_type,
    area_id,
    month,
    median_listing_price,
    round(mortgage_rate_pct, 3) as mortgage_rate_pct,
    round(payment)::integer as monthly_payment,
    round(payment * 12 / {{ var('max_income_share') }})::integer as income_needed,
    median_household_income,
    -- 1.0 means the median household can just afford the median listing. Left empty where
    -- income is capped, because the real income, and so the real ratio, is unknown.
    case when not income_is_capped then
        round(median_household_income * {{ var('max_income_share') }} / (payment * 12), 4)
    end as affordability_ratio,
    round(monthly_rent)::integer as monthly_rent,
    round(payment / monthly_rent, 4) as payment_to_rent
from priced
