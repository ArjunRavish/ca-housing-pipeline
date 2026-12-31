-- Serving database (Postgres). Safe to run on every publish.
create schema if not exists marts;
create schema if not exists ops;

create table if not exists marts.dim_area (
    area_type    text not null check (area_type in ('state', 'county', 'zip')),
    area_id      text not null,
    area_name    text not null,
    county_fips  text,
    county_name  text,
    median_household_income integer,
    income_is_capped boolean not null default false,
    row_hash     text not null,
    primary key (area_type, area_id)
);
-- For databases created before the column existed.
alter table marts.dim_area
    add column if not exists income_is_capped boolean not null default false;

create table if not exists marts.fct_listings_monthly (
    area_type    text not null,
    area_id      text not null,
    month        date not null,
    median_listing_price     integer,
    active_listings          integer,
    new_listings             integer,
    pending_listings         integer,
    price_reduced_listings   integer,
    median_days_on_market    integer,
    price_reduced_share      double precision,
    pending_ratio            double precision,
    price_per_sqft           integer,
    median_sqft              integer,
    price_mom                double precision,
    price_yoy                double precision,
    active_yoy               double precision,
    is_low_volume            boolean not null,
    heat_score               double precision,
    row_hash     text not null,
    primary key (area_type, area_id, month),
    foreign key (area_type, area_id) references marts.dim_area
);
create index if not exists fct_listings_month_idx
    on marts.fct_listings_monthly (area_type, month);

create table if not exists marts.fct_affordability_monthly (
    area_type    text not null,
    area_id      text not null,
    month        date not null,
    median_listing_price     integer,
    mortgage_rate_pct        double precision,
    monthly_payment          integer,
    income_needed            integer,
    median_household_income  integer,
    affordability_ratio      double precision,
    monthly_rent             integer,
    payment_to_rent          double precision,
    row_hash     text not null,
    primary key (area_type, area_id, month),
    foreign key (area_type, area_id) references marts.dim_area
);

create table if not exists marts.fct_building_permits_yearly (
    area_type    text not null,
    area_id      text not null,
    year         integer not null,
    through_month            integer not null check (through_month between 1 and 12),
    is_final                 boolean not null,
    single_family_units      integer not null,
    multifamily_units        integer not null,
    total_units              integer not null,
    row_hash     text not null,
    primary key (area_type, area_id, year),
    foreign key (area_type, area_id) references marts.dim_area
);

create table if not exists ops.pipeline_runs (
    run_id       bigint generated always as identity primary key,
    finished_at  timestamptz not null default now(),
    seconds      double precision not null,
    degraded     text[] not null,
    inserted     integer not null,
    updated      integer not null,
    deleted      integer not null
);

-- The version of each upstream file behind the published tables.
create table if not exists ops.source_versions (
    source       text primary key,
    version      text not null,
    etag         text,
    fetched_at   timestamptz not null,
    bytes_read   bigint not null,
    rows_read    bigint not null,
    rows_kept    bigint not null
);

-- Publishers restate past months. Every changed value is kept here, old and new.
create table if not exists ops.listing_revisions (
    run_id       bigint not null references ops.pipeline_runs,
    area_type    text not null,
    area_id      text not null,
    month        date not null,
    metric       text not null,
    old_value    double precision,
    new_value    double precision,
    primary key (run_id, area_type, area_id, month, metric)
);
