-- Our year-over-year change is calculated from price levels. Realtor.com publishes its own,
-- rounded to 4 places. If they disagree, the join, the types or the file has changed.
select f.area_type, f.area_id, f.month, f.price_yoy, c.publisher_price_yoy
from {{ ref('fct_listings_monthly') }} as f
inner join {{ ref('int_listings_checked') }} as c using (area_type, area_id, month)
where c.reject_reason is null
    and abs(f.price_yoy - c.publisher_price_yoy) > 0.0002
