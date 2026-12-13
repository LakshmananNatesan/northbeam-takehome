-- northbeam nna analysis

-- 1. base list of transactions we use for nna
-- only clean rows, only the 4 nna types, only oct 2025 - mar 2026
-- the amount is turned into cad here, and every query below reads from this one list

create or replace view nna_base as
select t.txn_id, t.account_number, a.primary_client_id as client_id, t.txn_type, t.report_month,
       cast(timezone('America/Toronto', t.txn_ts_local) as date) as txn_date_local, t.currency, t.counterparty,
       cast(t.signed_amount as decimal(18,2)) * cast(t.fx_rate as decimal(10,4)) as amount_cad,
       case when t.txn_type in ('DEP','TFI') then 'inflow'
            when t.txn_type in ('WDR','TFO') then 'outflow' end as direction
from transactions t
join accounts a on t.account_number = a.account_number
where t.use_in_reporting = true
  and t.txn_type in ('DEP','TFI','WDR','TFO')
  and t.report_month between '2025-10' and '2026-03';


-- 2. nna for each month
-- money in and money out are shown separately so we can see what moved

create or replace table nna_monthly as
select report_month,
       round(sum(case when txn_type = 'DEP' then amount_cad else 0 end), 2) as deposits,
       round(sum(case when txn_type = 'TFI' then amount_cad else 0 end), 2) as transfers_in,
       round(sum(case when txn_type = 'WDR' then amount_cad else 0 end), 2) as withdrawals,
       round(sum(case when txn_type = 'TFO' then amount_cad else 0 end), 2) as transfers_out,
       round(sum(case when direction = 'inflow'  then amount_cad else 0 end), 2) as gross_inflows,
       round(sum(case when direction = 'outflow' then amount_cad else 0 end), 2) as gross_outflows,
       round(sum(amount_cad), 2) as nna, count(*) as transactions
from nna_base
group by report_month
order by report_month;


-- 3. nna for each quarter
-- added up from the base list (not from the rounded months) so it is rounded only once

create or replace table nna_quarterly as
with cte1 as (
select *,
       case when right(report_month, 2) in ('01','02','03') then left(report_month, 4) || '-Q1'
            when right(report_month, 2) in ('04','05','06') then left(report_month, 4) || '-Q2'
            when right(report_month, 2) in ('07','08','09') then left(report_month, 4) || '-Q3'
            else left(report_month, 4) || '-Q4' end as quarter
from nna_base
)
select quarter,
       round(sum(case when direction = 'inflow'  then amount_cad else 0 end), 2) as gross_inflows,
       round(sum(case when direction = 'outflow' then amount_cad else 0 end), 2) as gross_outflows,
       round(sum(amount_cad), 2) as nna
from cte1
group by quarter
order by quarter;


-- 4. where did the money go
-- money going out is either a transfer to another firm (TFO) or a client withdrawal (WDR)
-- withdrawals have no firm name, so we label them 'client withdrawals'

create or replace table nna_outflows_by_firm as
with cte1 as (
select report_month, case when txn_type = 'WDR' then 'client withdrawals' else counterparty end as destination, amount_cad
from nna_base
where direction = 'outflow'
)
select report_month, destination, count(*) as transactions, round(sum(amount_cad), 2) as amount,
       round(100 * sum(amount_cad) / sum(sum(amount_cad)) over (partition by report_month), 1) as pct_of_month_outflows
from cte1
group by report_month, destination
order by report_month, amount;


-- 5. whose clients left
-- for every transfer out we look up the client's advisor on the transfer day and 60 days before
-- 60 days before shows who looked after the client before any change of advisor

create or replace table nna_outflows_by_advisor as
with cte1 as (
select *, txn_date_local - interval 60 day as date_60_before
from nna_base
where txn_type = 'TFO'
),
cte2 as (
select c.*, coalesce(a.advisor_name, 'No advisor') as advisor_on_txn_date,
       coalesce(b.advisor_name, 'No advisor') as advisor_60d_before
from cte1 c
left join advisor_history a                     -- advisor on the transfer day
       on a.client_id = c.client_id
      and c.txn_date_local between a.effective_from and coalesce(a.effective_to, date '9999-12-31')
left join advisor_history b                     -- advisor 60 days before
       on b.client_id = c.client_id
      and c.date_60_before between b.effective_from and coalesce(b.effective_to, date '9999-12-31')
)
select report_month, counterparty as destination, advisor_60d_before, advisor_on_txn_date,
       count(*) as transfers, count(distinct account_number) as accounts,
       count(distinct client_id) as clients, round(sum(amount_cad), 2) as amount
from cte2
group by report_month, destination, advisor_60d_before, advisor_on_txn_date
order by report_month, amount;


-- 6. the 10 biggest inflows and the 10 biggest outflows
-- shows whether a few large transfers are driving the months

create or replace table nna_top_movements as
with cte1 as (
select *, row_number() over (partition by direction order by abs(amount_cad) desc) as rank_in_direction
from nna_base
)
select direction, rank_in_direction as rank, txn_id, txn_date_local, report_month, account_number, client_id,
       txn_type, coalesce(counterparty, '-') as counterparty, currency, round(amount_cad, 2) as amount_cad
from cte1
where rank_in_direction <= 10
order by direction, rank;


-- 7. nna with and without harbourline
-- harbourline outflows are negative, so nna - harbourline adds them back
-- shows what each month would look like without this one event

create or replace table nna_excl_harbourline as
with cte1 as (
select report_month, sum(amount_cad) as nna,
       sum(case when counterparty like '%HARBOURLINE%' then amount_cad else 0 end) as harbourline
from nna_base
group by report_month
)
select report_month, round(nna, 2) as nna, round(harbourline, 2) as harbourline_outflows,
       round(nna - harbourline, 2) as nna_excl_harbourline
from cte1
union all
select 'Q1 2026', round(sum(nna), 2), round(sum(harbourline), 2), round(sum(nna - harbourline), 2)
from cte1
where report_month between '2026-01' and '2026-03'
order by report_month;