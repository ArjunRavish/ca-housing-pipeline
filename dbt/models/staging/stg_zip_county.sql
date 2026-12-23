-- Some ZIP codes cross county lines. Each goes to the county holding most of its land.
select
    zip,
    county_fips
from {{ source('raw', 'zip_county') }}
qualify row_number() over (
    partition by zip order by land_area::bigint desc, county_fips
) = 1
