{# Monthly principal and interest on a fixed-rate loan, plus property tax and insurance. #}
{% macro monthly_payment(price, rate_pct) %}
(
    {{ price }} * (1 - {{ var('down_payment') }})
        * ({{ rate_pct }} / 1200)
        / (1 - pow(1 + {{ rate_pct }} / 1200, -12 * {{ var('loan_years') }}))
    + {{ price }} * {{ var('tax_insurance_rate') }} / 12
)
{% endmacro %}
