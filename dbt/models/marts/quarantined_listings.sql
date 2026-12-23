-- Rows kept out of the marts, with the reason, so nothing disappears silently.
select * from {{ ref('int_listings_checked') }}
where reject_reason is not null
