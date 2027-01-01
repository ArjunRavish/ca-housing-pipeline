"""California housing dashboard. Run with `streamlit run dashboard/app.py`."""

import calendar
import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from db import database_url, read

SERIES = ["#257de0", "#f47230", "#00b894"]
BLUES = ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
DIVERGING = ["#dc3c3d", "#efefef", "#257de0"]
GRID, MUTED = "#e8e8e8", "#666666"

# label: (column, d3 format, diverging around zero, explanation)
METRICS = {
    "Median listing price": ("median_listing_price", "$,.0f", False, "Median asking price."),
    "Price change, 1 year": (
        "price_yoy",
        "+.1%",
        True,
        "Median asking price against the same month last year.",
    ),
    "Market heat": (
        "heat_score",
        ".0f",
        False,
        "0 to 100, against other counties this month: sells faster, more listings under "
        "contract, fewer price cuts. It describes the present and does not forecast prices.",
    ),
    "Affordability": (
        "affordability_ratio",
        ".2f",
        False,
        "Income of the median household divided by the income needed for the median listing. "
        "At 1.0 they can just afford it.",
    ),
    "Buying vs renting": (
        "payment_to_rent",
        ".2f",
        False,
        "Monthly cost of owning the median listing divided by the typical rent. At 2.0, owning "
        "costs twice as much. Homes for sale are often larger than rentals. Repairs, HOA fees "
        "and the equity an owner builds are not counted. Gray counties have no rent data.",
    ),
    "Active listings": ("active_listings", ",.0f", False, "Homes for sale during the month."),
}

st.set_page_config(page_title="California housing", page_icon="🏠", layout="wide")


@st.cache_data
def county_shapes() -> dict:
    return json.loads((Path(__file__).parent / "ca_counties.geojson").read_text())


def styled(chart: alt.Chart) -> alt.Chart:
    return (
        chart.configure_axis(
            gridColor=GRID, domainColor=GRID, tickColor=GRID, labelColor=MUTED, titleColor=MUTED
        )
        .configure_view(strokeWidth=0)
        .configure_legend(labelColor=MUTED, titleColor=MUTED)
    )


def percent(value) -> str | None:
    return None if pd.isna(value) else f"{value:+.1%}"


MARKET = """
    select l.*, a.area_name, a.county_fips, p.monthly_payment, p.income_needed,
           p.affordability_ratio, p.mortgage_rate_pct, p.payment_to_rent
    from {marts}.fct_listings_monthly l
    join {marts}.dim_area a using (area_type, area_id)
    left join {marts}.fct_affordability_monthly p using (area_type, area_id, month)
"""

state = read(MARKET + " where l.area_type = 'state' order by l.month")
counties = read(MARKET + " where l.area_type = 'county' order by l.month")
state["month"] = pd.to_datetime(state["month"])
counties["month"] = pd.to_datetime(counties["month"])
now = state.iloc[-1]
latest = counties[counties["month"] == now["month"]]

st.title("California housing market")
st.caption(f"Listings through {now['month']:%B %Y}. Updated automatically.")

cards = st.columns(4)
cards[0].metric(
    "Median listing price",
    f"${now['median_listing_price']:,.0f}",
    percent(now["price_yoy"]),
    delta_color="off",
)
cards[1].metric(
    "Active listings",
    f"{now['active_listings']:,.0f}",
    percent(now["active_yoy"]),
    delta_color="off",
)
cards[2].metric("Median days on market", f"{now['median_days_on_market']:.0f}")
if pd.isna(now["income_needed"]):
    cards[3].metric("Income needed", "No data")
else:
    cards[3].metric(
        "Income needed",
        f"${now['income_needed']:,.0f}",
        help="Yearly household income to buy the median listing with 20% down, spending 30% of "
        "income on the mortgage, property tax and insurance.",
    )
st.caption("Changes are against the same month last year.")

market_tab, permits_tab, zip_tab, pipeline_tab = st.tabs(
    ["Counties", "New homes", "ZIP codes", "Pipeline"]
)

with market_tab:
    available = [m for m, (column, *_) in METRICS.items() if latest[column].notna().any()]
    left, right = st.columns([1, 2])
    metric = left.selectbox("Measure", available)
    names = sorted(latest["area_name"])
    chosen = right.multiselect(
        "Compare counties (up to 3)",
        names,
        default=["Los Angeles", "San Francisco", "Riverside"],
        max_selections=3,
    )
    column, fmt, diverging, explanation = METRICS[metric]
    st.caption(explanation)

    map_side, line_side = st.columns(2)
    if diverging:
        limit = float(latest[column].abs().quantile(0.95))
        scale = alt.Scale(domain=[-limit, 0, limit], range=DIVERGING, clamp=True)
    else:
        scale = alt.Scale(range=BLUES)
    shapes = alt.Data(values=county_shapes()["features"])
    base = alt.Chart(shapes).mark_geoshape(fill="#f2f2f2", stroke="white", strokeWidth=0.8)
    filled = (
        alt.Chart(shapes)
        .mark_geoshape(stroke="white", strokeWidth=0.8)
        .transform_lookup(
            lookup="id",
            from_=alt.LookupData(
                latest[["area_id", "area_name", column]], "area_id", ["area_name", column]
            ),
        )
        .transform_filter(f"isValid(datum.{column})")
        .encode(
            color=alt.Color(
                f"{column}:Q",
                scale=scale,
                legend=alt.Legend(title=None, format=fmt, orient="top", gradientLength=260),
            ),
            tooltip=[
                alt.Tooltip("area_name:N", title="County"),
                alt.Tooltip(f"{column}:Q", title=metric, format=fmt),
            ],
        )
    )
    with map_side:
        st.subheader(f"{metric}, {now['month']:%B %Y}")
        county_map = (base + filled).project("mercator").properties(height=460)
        st.altair_chart(styled(county_map), width="stretch")

    with line_side:
        st.subheader(f"{metric} over time")
        history = counties[counties["area_name"].isin(chosen) & counties[column].notna()]
        if history.empty:
            st.info("Choose a county to see its history.")
        else:
            color = alt.Color(
                "area_name:N",
                scale=alt.Scale(domain=chosen, range=SERIES[: len(chosen)]),
                legend=alt.Legend(title=None, orient="top"),
            )
            hover = alt.selection_point(
                fields=["month"], nearest=True, on="pointerover", empty=False
            )
            y_axis = alt.Y(f"{column}:Q", title=None, axis=alt.Axis(format=fmt, tickCount=5))
            x_axis = alt.X("month:T", title=None, axis=alt.Axis(grid=False, format="%Y"))
            chart = alt.Chart(history).encode(x=x_axis)
            lines = chart.mark_line(strokeWidth=2).encode(y=y_axis, color=color)
            points = (
                chart.mark_point(size=70, filled=True, stroke="white", strokeWidth=2)
                .encode(
                    y=y_axis,
                    color=color,
                    opacity=alt.condition(hover, alt.value(1), alt.value(0)),
                    tooltip=[
                        alt.Tooltip("area_name:N", title="County"),
                        alt.Tooltip("month:T", title="Month", format="%B %Y"),
                        alt.Tooltip(f"{column}:Q", title=metric, format=fmt),
                    ],
                )
                .add_params(hover)
            )
            rule = chart.mark_rule(color="#bbbbbb").transform_filter(hover)
            st.altair_chart(styled((rule + lines + points).properties(height=460)), width="stretch")

    with st.expander("Every county as a table"):
        table = latest.sort_values(column, ascending=False)[
            ["area_name", *(c for c, *_ in METRICS.values()), "median_days_on_market"]
        ]
        st.dataframe(
            table.rename(columns={c: name for name, (c, *_) in METRICS.items()}).rename(
                columns={"area_name": "County", "median_days_on_market": "Days on market"}
            ),
            hide_index=True,
            width="stretch",
        )

with permits_tab:
    permits = read(
        """
        select p.*, a.area_name, l.homes_for_sale
        from {marts}.fct_building_permits_yearly p
        join {marts}.dim_area a using (area_type, area_id)
        left join (
            select area_type, area_id, extract(year from month) as year,
                   cast(avg(active_listings) as double precision) as homes_for_sale
            from {marts}.fct_listings_monthly
            group by 1, 2, 3
        ) l using (area_type, area_id, year)
        order by p.area_type desc, a.area_name, p.year
        """
    )
    if permits.empty:
        st.info("No building permit data yet.")
    else:
        chart_side, table_side = st.columns(2)
        with chart_side:
            area = st.selectbox("Area", permits["area_name"].unique())
            st.subheader(f"Homes permitted per year, {area}")
            homes = permits[permits["area_name"] == area].copy()
            homes["label"] = [
                str(year) if month == 12 else f"{year} to {calendar.month_abbr[month]}"
                for year, month in zip(homes["year"], homes["through_month"], strict=True)
            ]
            kinds = {
                "single_family_units": "Single-family homes",
                "multifamily_units": "Homes in buildings with 2 or more",
            }
            by_kind = homes.rename(columns=kinds).melt(
                ["label", "total_units"], list(kinds.values()), "kind", "units"
            )
            # Two lines, so that "2026 to Nov" does not run into its neighbor.
            years = alt.Axis(
                labelAngle=0, labelExpr="[slice(datum.label, 0, 4), slice(datum.label, 5)]"
            )
            bars = (
                alt.Chart(by_kind)
                .mark_bar(stroke="white", strokeWidth=1)
                .encode(
                    x=alt.X("label:N", title=None, sort=None, axis=years),
                    y=alt.Y("units:Q", title=None, axis=alt.Axis(format=",.0f", tickCount=5)),
                    color=alt.Color(
                        "kind:N",
                        scale=alt.Scale(domain=list(kinds.values()), range=SERIES[:2]),
                        legend=alt.Legend(title=None, orient="top", labelLimit=300),
                    ),
                    tooltip=[
                        alt.Tooltip("label:N", title="Year"),
                        alt.Tooltip("kind:N", title="Type"),
                        alt.Tooltip("units:Q", title="Homes", format=",.0f"),
                        alt.Tooltip("total_units:Q", title="Total that year", format=",.0f"),
                    ],
                )
            )
            st.altair_chart(styled(bars.properties(height=430)), width="stretch")

        with table_side:
            # Only complete years, so that every county is compared over the same 12 months.
            complete = permits[
                (permits["area_type"] == "county") & (permits["through_month"] == 12)
            ]
            year = complete["year"].max()
            ranked = complete[complete["year"] == year].copy()
            ranked["per_1000"] = (ranked["total_units"] / ranked["homes_for_sale"] * 1000).round()
            ranked["homes_for_sale"] = ranked["homes_for_sale"].round()
            st.subheader(f"Every county, {year}")
            st.caption(
                f"Homes permitted in {year} for every 1,000 homes on the market in an average "
                "month. A high number means many new homes are planned compared with what buyers "
                "had to choose from. Counts can be too low where local offices do not report."
            )
            st.dataframe(
                ranked.sort_values("per_1000", ascending=False),
                column_order=["area_name", "total_units", "homes_for_sale", "per_1000"],
                hide_index=True,
                width="stretch",
                height=430,
                column_config={
                    "area_name": "County",
                    "total_units": st.column_config.NumberColumn(
                        "Homes permitted", format="localized"
                    ),
                    "homes_for_sale": st.column_config.NumberColumn(
                        "Homes for sale", format="localized"
                    ),
                    "per_1000": st.column_config.NumberColumn(
                        "Per 1,000 for sale", format="localized"
                    ),
                },
            )

with zip_tab:
    zips = read(
        """
        select a.area_id as zip, a.area_name as city, a.county_name as county,
               a.income_is_capped, l.median_listing_price, l.price_yoy, l.active_listings,
               l.median_days_on_market, l.heat_score, p.income_needed, p.affordability_ratio,
               p.monthly_payment, p.monthly_rent, p.payment_to_rent
        from {marts}.fct_listings_monthly l
        join {marts}.dim_area a using (area_type, area_id)
        left join {marts}.fct_affordability_monthly p using (area_type, area_id, month)
        where l.area_type = 'zip' and l.month = %s and not l.is_low_volume
        order by l.heat_score desc nulls last
        """,
        (now["month"].date(),),
    )
    search, price_side, order_side = st.columns(3)
    text = search.text_input("Search by city, county or ZIP code")
    top_price = price_side.slider("Highest median price ($ thousands)", 200, 5000, 5000, 50)
    order = order_side.selectbox("Show first", ["Hottest", "Cheapest to buy compared with rent"])
    if order != "Hottest":
        zips = zips.dropna(subset="payment_to_rent").sort_values("payment_to_rent")
    if top_price < 5000:
        zips = zips[zips["median_listing_price"] <= top_price * 1000]
    if text:
        haystack = zips["zip"] + " " + zips["city"] + " " + zips["county"].fillna("")
        zips = zips[haystack.str.contains(text, case=False, regex=False)]
    columns = ["zip", "city", "county", "median_listing_price"]
    if order == "Hottest":
        columns += ["price_yoy", "active_listings", "median_days_on_market", "heat_score"]
        columns += ["income_needed", "affordability_ratio"]
    else:
        columns += ["monthly_payment", "monthly_rent", "payment_to_rent", "active_listings"]
    having = "" if order == "Hottest" else " and rent data"
    st.caption(f"{len(zips):,} ZIP codes with at least 10 active listings{having}.")
    if order == "Hottest" and zips["income_is_capped"].any():
        st.caption(
            "Affordability is blank where the Census gives no exact income, only that it is more "
            "than $250,000 or less than $2,500."
        )
    zips["price_yoy"] = zips["price_yoy"] * 100
    st.dataframe(
        zips,
        column_order=columns,
        hide_index=True,
        width="stretch",
        height=520,
        column_config={
            "zip": "ZIP",
            "city": "City",
            "county": "County",
            "median_listing_price": st.column_config.NumberColumn("Median price", format="dollar"),
            "price_yoy": st.column_config.NumberColumn("1-year change", format="%+.1f%%"),
            "active_listings": "Active listings",
            "median_days_on_market": "Days on market",
            "heat_score": st.column_config.ProgressColumn(
                "Heat", min_value=0, max_value=100, format="%.0f"
            ),
            "income_needed": st.column_config.NumberColumn("Income needed", format="dollar"),
            "affordability_ratio": st.column_config.NumberColumn("Affordability", format="%.2f"),
            "monthly_payment": st.column_config.NumberColumn("Cost to own", format="dollar"),
            "monthly_rent": st.column_config.NumberColumn("Rent", format="dollar"),
            "payment_to_rent": st.column_config.NumberColumn("Buying vs renting", format="%.2f"),
        },
    )

with pipeline_tab:
    if not database_url():
        st.info("Run history is kept in Postgres. This dashboard is reading the local file.")
    else:
        st.subheader("Sources behind this page")
        st.dataframe(
            read("select source, fetched_at, rows_read, rows_kept from ops.source_versions"),
            hide_index=True,
            width="stretch",
        )
        st.subheader("Latest runs")
        st.dataframe(
            read("select * from ops.pipeline_runs order by run_id desc limit 20"),
            hide_index=True,
            width="stretch",
        )
        st.subheader("Past values the publisher has changed")
        st.dataframe(
            read("""
                select r.finished_at, v.metric, count(*) as changed_values
                from ops.listing_revisions v join ops.pipeline_runs r using (run_id)
                group by 1, 2 order by 1 desc, 3 desc
            """),
            hide_index=True,
            width="stretch",
        )

st.caption(
    "Data: Realtor.com residential listings, Freddie Mac mortgage rates via FRED, US Census "
    "Bureau incomes and building permits, Zillow Observed Rent Index."
)
