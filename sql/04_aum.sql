-- AUM analysis for northbeam

-- 1. find funds whose price missed a split
-- for each fund and month-end we look at the typical change in units (median across accounts)
-- if units jumped by a whole number (like x10) but the price did not drop, the price is old
-- split_factor = what we divide that price by (1 = nothing to fix)

create or replace table aum_split_detection as
with cte1 as (
select symbol, as_of_date, max(price) as price, median(qty_ratio) as median_qty_ratio, count(*) as positions
from month_end_holdings
where use_in_reporting = true
group by symbol, as_of_date
),
cte2 as (
select *, lag(price) over (partition by symbol order by as_of_date) as prev_price
from cte1
)
select symbol, as_of_date, prev_price, price, round(median_qty_ratio, 3) as median_qty_ratio, positions,
       case when round(median_qty_ratio) >= 2                              -- units at least doubled
             and abs(median_qty_ratio - round(median_qty_ratio)) < 0.1    -- by a whole number
             and price / prev_price > 0.5                                  -- but the price did not drop
            then round(median_qty_ratio)
            else 1 end as split_factor
from cte2;


-- 2. value of every holding in cad
-- one row per account x fund x month-end
-- price_adj = price fixed for a missed split, then value = quantity x price_adj x fx rate

create or replace view aum_positions as
select h.as_of_date, h.account_number, a.primary_client_id as client_id, h.symbol, h.currency,
       h.quantity, h.price, s.split_factor,
       h.price / s.split_factor as price_adj,
       h.fx_rate,
       h.quantity * h.price / s.split_factor as value_local,
       h.quantity * h.price / s.split_factor * h.fx_rate as value_cad
from month_end_holdings h
join accounts a on h.account_number = a.account_number
join aum_split_detection s on s.symbol = h.symbol and s.as_of_date = h.as_of_date
where h.use_in_reporting = true;


-- 3. aum for each month-end
-- also: how much is held in us dollars, how many accounts hold money, and the average balance

create or replace table aum_monthly as
select as_of_date,
       round(sum(case when currency = 'CAD' then value_cad   else 0 end), 2) as cad_holdings,
       round(sum(case when currency = 'USD' then value_local else 0 end), 2) as usd_holdings_in_usd,
       max(case when currency = 'USD' then fx_rate end) as usdcad_rate,
       round(sum(case when currency = 'USD' then value_cad   else 0 end), 2) as usd_holdings_in_cad,
       round(sum(value_cad), 2) as aum,
       round(100 * sum(case when currency = 'USD' then value_cad else 0 end) / sum(value_cad), 1) as pct_in_usd,
       count(distinct account_number) as funded_accounts,
       round(sum(value_cad) / count(distinct account_number), 2) as avg_balance_per_funded_account,
       count(*) as positions
from aum_positions
group by as_of_date
order by as_of_date;


-- 4. what happened to each advisor's clients
-- every client keeps the advisor they had on 31 dec 2025, then we follow their money to march

create or replace table aum_by_advisor as
with cte1 as (
select p.*, case when b.advisor_name is null then 'No advisor' else b.advisor_name end as advisor_at_dec31
from aum_positions p
left join advisor_history b
       on b.client_id = p.client_id
      and b.effective_from <= date '2025-12-31'
      and (b.effective_to is null or b.effective_to >= date '2025-12-31')
)
select advisor_at_dec31,
       round(sum(case when as_of_date = date '2025-12-31' then value_cad else 0 end), 2) as aum_2025_12_31,
       round(sum(case when as_of_date = date '2026-01-31' then value_cad else 0 end), 2) as aum_2026_01_31,
       round(sum(case when as_of_date = date '2026-02-28' then value_cad else 0 end), 2) as aum_2026_02_28,
       round(sum(case when as_of_date = date '2026-03-31' then value_cad else 0 end), 2) as aum_2026_03_31,
       round(sum(case when as_of_date = date '2026-03-31' then value_cad else 0 end)
           - sum(case when as_of_date = date '2025-12-31' then value_cad else 0 end), 2) as change_dec_to_mar,
       count(distinct case when as_of_date = date '2025-12-31' then client_id end) as clients_dec31,
       count(distinct case when as_of_date = date '2026-03-31' then client_id end) as clients_mar31
from cte1
group by advisor_at_dec31
order by change_dec_to_mar;


-- 5. how much of aum sits with the biggest clients
-- add up each client's money, rank them, and see the share held by the top 1, 5 and 10

create or replace table aum_concentration as
with cte1 as (
select as_of_date, client_id, sum(value_cad) as client_aum
from aum_positions
group by as_of_date, client_id
),
cte2 as (
select *, row_number() over (partition by as_of_date order by client_aum desc) as rnk,
       sum(client_aum) over (partition by as_of_date) as total_aum,
       count(*) over (partition by as_of_date) as clients
from cte1
)
select as_of_date, max(clients) as clients_with_assets,
       round(100 * sum(case when rnk <= 1  then client_aum else 0 end) / max(total_aum), 1) as pct_top_1,
       round(100 * sum(case when rnk <= 5  then client_aum else 0 end) / max(total_aum), 1) as pct_top_5,
       round(100 * sum(case when rnk <= 10 then client_aum else 0 end) / max(total_aum), 1) as pct_top_10
from cte2
group by as_of_date
order by as_of_date;


-- 6. roll-forward: why aum changed from one month-end to the next
-- closing = opening + nna + dividends + fees + bonuses + internal transfers + fx effect + market movement
-- fx effect = us dollar holdings at the start x change in the usd/cad rate
-- market movement = whatever is left over (we have no trade data, so it also picks up timing differences)

create or replace table aum_rollforward as
with cte1 as (
select as_of_date, strftime(as_of_date, '%Y-%m') as month, aum, usd_holdings_in_usd, usdcad_rate,
       lag(as_of_date) over (order by as_of_date) as prev_date,
       lag(aum) over (order by as_of_date) as opening_aum,
       lag(usd_holdings_in_usd) over (order by as_of_date) as opening_usd,
       lag(usdcad_rate) over (order by as_of_date) as opening_rate
from aum_monthly
),
cte2 as (
select report_month as month,
       sum(case when txn_type in ('DEP','TFI','WDR','TFO') then signed_amount * fx_rate else 0 end) as nna,
       sum(case when txn_type = 'DIV' then signed_amount * fx_rate else 0 end) as distributions,
       sum(case when txn_type = 'FEE' then signed_amount * fx_rate else 0 end) as fees,
       sum(case when txn_type = 'BON' then signed_amount * fx_rate else 0 end) as referral_bonuses,
       sum(case when txn_type = 'ITR' then signed_amount * fx_rate else 0 end) as internal_transfers
from transactions
where use_in_reporting = true
group by report_month
),
cte3 as (
select s.month, s.prev_date as opening_date, s.opening_aum,
       f.nna, f.distributions, f.fees, f.referral_bonuses, f.internal_transfers,
       s.opening_usd * (s.usdcad_rate - s.opening_rate) as fx_effect,
       s.as_of_date as closing_date, s.aum as closing_aum
from cte1 s
join cte2 f on f.month = s.month
where s.prev_date is not null
)
select month, opening_date, round(opening_aum, 2) as opening_aum, round(nna, 2) as nna,
       round(distributions, 2) as distributions, round(fees, 2) as fees, round(referral_bonuses, 2) as referral_bonuses,
       round(internal_transfers, 2) as internal_transfers, round(fx_effect, 2) as fx_effect,
       round(closing_aum - opening_aum - nna - distributions - fees - referral_bonuses
             - internal_transfers - fx_effect, 2) as market_movement_residual,
       closing_date, round(closing_aum, 2) as closing_aum
from cte3
order by month;


-- 7. key-person risk: if an advisor left tomorrow, how much aum goes with them?
-- uses each client's advisor on 31 mar 2026 (A-000 is the House Account, which has no named advisor)

create or replace table aum_key_person_risk as
with cte1 as (
select client_id, sum(value_cad) as client_aum
from aum_positions
where as_of_date = date '2026-03-31'
group by client_id
),
cte2 as (
select c.*, b.advisor_id, case when b.advisor_name is null then 'No advisor' else b.advisor_name end as advisor_name
from cte1 c
left join advisor_history b
       on b.client_id = c.client_id
      and b.effective_from <= date '2026-03-31'
      and (b.effective_to is null or b.effective_to >= date '2026-03-31')
)
select advisor_id, advisor_name, count(*) as clients, round(sum(client_aum), 2) as aum_mar31,
       round(100 * sum(client_aum) / sum(sum(client_aum)) over (), 1) as pct_of_total_aum,
       round(100 * max(client_aum) / sum(client_aum), 1) as pct_of_book_in_largest_client,
       row_number() over (order by sum(client_aum) desc) as risk_rank
from cte2
group by advisor_id, advisor_name
order by aum_mar31 desc;


-- 8. aum with nobody looking after it, at each month-end
-- counted: clients in the House Account, and clients who had an advisor before but have none now
-- not counted: self-directed clients who never had an advisor (that is their choice)

create or replace table aum_unprotected as
with cte1 as (
select as_of_date, client_id, sum(value_cad) as client_aum
from aum_positions
group by as_of_date, client_id
),
cte2 as (
select c.*, b.advisor_id,
       exists (select 1 from advisor_history x
               where x.client_id = c.client_id and x.effective_from <= c.as_of_date) as ever_had_advisor
from cte1 c
left join advisor_history b
       on b.client_id = c.client_id
      and b.effective_from <= c.as_of_date
      and (b.effective_to is null or b.effective_to >= c.as_of_date)
)
select as_of_date,
       count(case when advisor_id = 'A-000' then 1 end) as house_account_clients,
       round(sum(case when advisor_id = 'A-000' then client_aum else 0 end), 2) as house_account_aum,
       count(case when advisor_id is null and ever_had_advisor then 1 end) as coverage_gap_clients,
       round(sum(case when advisor_id is null and ever_had_advisor then client_aum else 0 end), 2) as coverage_gap_aum,
       round(100 * sum(case when advisor_id = 'A-000' or (advisor_id is null and ever_had_advisor)
                            then client_aum else 0 end) / sum(client_aum), 1) as pct_of_aum_unprotected
from cte2
group by as_of_date
order by as_of_date;


-- 9. organic growth: did aum change because of clients or because of markets?
-- organic growth = nna / opening aum (client money)
-- market + fx    = (market movement + fx effect) / opening aum
-- the q1 row adds up jan-mar and divides by the 31 dec opening aum

create or replace table aum_organic_growth as
with cte1 as (
select month as period, opening_aum, nna, market_movement_residual + fx_effect as market_and_fx, closing_aum
from aum_rollforward
),
cte2 as (
select 'Q1 2026' as period,
       max(case when month = '2026-01' then opening_aum end) as opening_aum,      -- start of january
       sum(nna) as nna,
       sum(market_movement_residual + fx_effect) as market_and_fx,
       max(case when month = '2026-03' then closing_aum end) as closing_aum       -- end of march
from aum_rollforward
where month between '2026-01' and '2026-03'
)
select period, opening_aum, nna,
       round(100 * nna / opening_aum, 1) as organic_growth_pct,
       round(market_and_fx, 2) as market_and_fx,
       round(100 * market_and_fx / opening_aum, 1) as market_and_fx_growth_pct,
       closing_aum,
       round(100 * (closing_aum - opening_aum) / opening_aum, 1) as total_aum_change_pct
from (select * from cte1 union all select * from cte2)
order by period;