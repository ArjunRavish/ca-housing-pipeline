-- Homes authorized per year. The newest year may be a part year, and through_month says how
-- far it goes, so that it is not compared with a full one by mistake.
with areas as (
    select 'county' as area_type, county_fips as area_id, * exclude (county_fips)
    from {{ ref('stg_building_permits') }}
    union all
    select 'state' as area_type, 'CA' as area_id, * exclude (county_fips)
    from {{ ref('stg_building_permits') }}
)

select
    area_type,
    area_id,
    year,
    through_month,
    is_final,
    sum(single_family_units)::integer as single_family_units,
    sum(multifamily_units)::integer as multifamily_units,
    sum(single_family_units + multifamily_units)::integer as total_units
from areas
group by all
