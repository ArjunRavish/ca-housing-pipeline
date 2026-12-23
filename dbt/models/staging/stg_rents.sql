{% for area in ['county', 'zip'] %}
select
    '{{ area }}' as area_type,
    area_id,
    date_trunc('month', month_end::date)::date as month,
    rent::double as monthly_rent
from {{ source('raw', 'rents_' ~ area) }}
{% if not loop.last %}union all{% endif %}
{% endfor %}
