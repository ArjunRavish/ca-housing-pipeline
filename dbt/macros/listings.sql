{# Text columns from the raw listings files, with the type each should have. #}
{% macro listing_metrics() %}
  {{ return({
    'median_listing_price': 'median_listing_price',
    'active_listing_count': 'active_listings',
    'median_days_on_market': 'median_days_on_market',
    'new_listing_count': 'new_listings',
    'price_reduced_count': 'price_reduced_listings',
    'price_reduced_share': 'price_reduced_share',
    'pending_listing_count': 'pending_listings',
    'pending_ratio': 'pending_ratio',
    'median_listing_price_per_square_foot': 'price_per_sqft',
    'median_square_feet': 'median_sqft',
    'total_listing_count': 'total_listings',
    'median_listing_price_yy': 'publisher_price_yoy',
  }) }}
{% endmacro %}

{# The state, county and ZIP files share a layout, so they share a staging model. #}
{% macro stage_listings(source_name, area_type, id_column, name_column) %}
select
    '{{ area_type }}' as area_type,
    {{ id_column }} as area_id,
    {{ title_case("regexp_replace(" ~ name_column ~ ", ', ca$', '', 'i')") }} as area_name,
    try_strptime(month_date_yyyymm, '%Y%m')::date as month,
    {%- for raw_name, name in listing_metrics().items() %}
    try_cast({{ raw_name }} as double) as {{ name }},
    {%- endfor %}
    -- True when a value was present but was not a number.
    {% for raw_name in listing_metrics() -%}
    ({{ raw_name }} is not null and try_cast({{ raw_name }} as double) is null)
    {%- if not loop.last %} or {% endif %}
    {% endfor -%}
    as has_bad_number
from {{ source('raw', source_name) }}
{% endmacro %}

{% macro title_case(expression) %}
array_to_string(
    list_transform(
        string_split(lower({{ expression }}), ' '),
        lambda w: upper(w[1]) || w[2:]
    ), ' ')
{% endmacro %}
