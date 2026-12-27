-- The Census writes "not available" as a large negative number.
select
    case
        when geo_id like '0400000US%' then 'state'
        when geo_id like '0500000US%' then 'county'
        else 'zip'
    end as area_type,
    case when geo_id = '0400000US06' then 'CA' else split_part(geo_id, 'US', 2) end as area_id,
    median_income::integer as median_household_income,
    -- The Census writes any median above $250,000 as 250,001, and below $2,500 as 2,499.
    median_income::integer not between 2500 and 250000 as income_is_capped
from {{ source('raw', 'household_income') }}
where try_cast(median_income as integer) > 0
