with areas as (
    select area_type, area_id, arg_max(area_name, month) as area_name
    from {{ ref('int_listings_checked') }}
    where reject_reason is null
    group by all
),

with_county as (
    select
        areas.*,
        case areas.area_type
            when 'county' then areas.area_id
            when 'zip' then zip_county.county_fips
        end as county_fips
    from areas
    left join {{ ref('stg_zip_county') }} as zip_county
        on areas.area_type = 'zip' and areas.area_id = zip_county.zip
)

select
    a.area_type,
    a.area_id,
    a.area_name,
    a.county_fips,
    county.area_name as county_name,
    income.median_household_income,
    coalesce(income.income_is_capped, false) as income_is_capped
from with_county as a
left join areas as county
    on county.area_type = 'county' and a.county_fips = county.area_id
left join {{ ref('stg_household_income') }} as income
    on a.area_type = income.area_type and a.area_id = income.area_id
