-- survey_date is '2025' for a final year, or '202611' for January through November 2026.
select
    county_fips,
    left(survey_date, 4)::integer as year,
    case when length(survey_date) = 6 then right(survey_date, 2)::integer else 12 end
        as through_month,
    length(survey_date) = 4 as is_final,
    units_1::integer as single_family_units,
    units_2::integer + units_3_4::integer + units_5_plus::integer as multifamily_units
from {{ source('raw', 'building_permits') }}
