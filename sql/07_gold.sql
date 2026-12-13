-- gold layer for reporting

-- ===== dimensions =====

-- 1. calendar: one row per day, sep 2025 - apr 2026 (covers every date in the facts)

create or replace table gold_dim_date as
select make_date(year(d), month(d), day(d)) as date, year(d) as year,
       concat(year(d), '-Q', quarter(d)) as quarter,
       strftime(d, '%Y-%m') as month, strftime(d, '%b %Y') as month_name, day(d) as day,
       d = last_day(d) as is_month_end
from generate_series(timestamp '2025-09-01', timestamp '2026-04-30', interval 1 day) as g(d);


-- 2. transaction types: the nna rules kept as data
-- to change what counts in nna, change in_nna here, not in power bi

create or replace table gold_dim_txn_type as
select * from (values
    ('DEP', 'client deposit',                        'inflow',   true,  true),
    ('TFI', 'transfer in from another firm',         'inflow',   true,  true),
    ('WDR', 'client withdrawal',                     'outflow',  true,  false),
    ('TFO', 'transfer out to another firm',          'outflow',  true,  false),
    ('ITR', 'transfer between northbeam accounts',   'internal', false, false),
    ('DIV', 'dividend / income',                     'income',   false, false),
    ('FEE', 'advisory fee',                          'fee',      false, false),
    ('BON', 'referral bonus paid by northbeam',      'bonus',    false, false)
) as v(txn_type, description, category, in_nna, in_gross_inflows);


-- 3. funds (asset class is a guess from the fund name, to be confirmed with the product team)

create or replace table gold_dim_security as
select distinct symbol, currency,
       case symbol when 'NBEQ' then 'equity'    when 'NBGL'   then 'global equity'
                   when 'NBBD' then 'bonds'     when 'NBCASH' then 'cash'
                   when 'NBUS' then 'us equity' when 'NBUSB'  then 'us bonds'
                   else 'unknown' end as asset_class
from month_end_holdings;


-- 4. clients, without name, email or address

create or replace table gold_dim_client as
select client_id, service_tier, country, province_state, signup_date, referral_code,
       case when flags like '%no_account%' then true else false end as has_no_account,
       case when flags like '%heavily_used_referral_code%' then true else false end as referral_code_flagged
from clients;


-- 5. accounts: one row per account, owned by the primary holder

create or replace table gold_dim_account as
select a.account_number, a.primary_client_id as client_id, a.account_type, a.currency,
       a.open_date, a.status, a.close_date,
       exists (select 1 from account_holders h
               where h.account_number = a.account_number and h.ownership = 'Joint') as is_joint
from accounts a;


-- 6. joint account holders
-- do not join the facts through this table, it would count joint accounts twice

create or replace table gold_bridge_account_holder as
select account_number, client_id, ownership
from account_holders;


-- 7. advisor history: one row per client per advisor period
-- the advisor on a date is the row where effective_from <= date <= effective_to (no end date = current)

create or replace table gold_dim_advisor_history as
select client_id, advisor_id, advisor_name, effective_from, effective_to,
       effective_to is null as is_current, gap_days as gap_days_before_next
from advisor_history;


-- ===== facts =====

-- 8. one row per clean transaction (all types), in cad, with the advisor on the transaction day

create or replace table gold_fct_transaction as
with cte1 as (
select t.txn_id, timezone('America/Toronto', t.txn_ts_local) as local_ts, t.report_month,
       t.account_number, a.primary_client_id as client_id, t.txn_type, t.currency,
       t.signed_amount as amount_original, t.fx_rate, t.signed_amount * t.fx_rate as amount_cad,
       t.counterparty, t.flags as data_quality_flags
from transactions t
join accounts a on t.account_number = a.account_number
where t.use_in_reporting = true
),
cte2 as (
select * exclude (local_ts), make_date(year(local_ts), month(local_ts), day(local_ts)) as txn_date
from cte1
)
select c.*, case when b.advisor_name is null then 'No advisor' else b.advisor_name end as advisor_at_txn
from cte2 c
left join advisor_history b
       on b.client_id = c.client_id
      and b.effective_from <= c.txn_date
      and (b.effective_to is null or b.effective_to >= c.txn_date);


-- 9. one row per holding (account x fund x month-end), split fixed and in cad, with the advisor on that day

create or replace table gold_fct_holding_snapshot as
select p.as_of_date, p.account_number, p.client_id, p.symbol, p.currency, p.quantity, p.price,
       p.split_factor, p.price_adj, p.fx_rate, p.value_local, p.value_cad,
       case when b.advisor_name is null then 'No advisor' else b.advisor_name end as advisor_at_snapshot
from aum_positions p
left join advisor_history b
       on b.client_id = p.client_id
      and b.effective_from <= p.as_of_date
      and (b.effective_to is null or b.effective_to >= p.as_of_date);


-- 10.  monthly tables for the power bi summary pages

create or replace table gold_fct_nna_monthly as
select m.*,
       case when right(report_month, 2) in ('01','02','03') then left(report_month, 4) || '-Q1'
            when right(report_month, 2) in ('04','05','06') then left(report_month, 4) || '-Q2'
            when right(report_month, 2) in ('07','08','09') then left(report_month, 4) || '-Q3'
            else left(report_month, 4) || '-Q4' end as quarter
from nna_monthly m;

create or replace table gold_fct_aum_monthly as
select m.*, r.opening_aum, r.nna, r.distributions, r.fees, r.referral_bonuses,
       r.internal_transfers, r.fx_effect, r.market_movement_residual
from aum_monthly m
left join aum_rollforward r on r.closing_date = m.as_of_date;


-- 11. every number leadership was told, next to ours, with the trust verdict

create or replace table gold_kpi_reconciliation as
select k.*, s.verdict, s.reason
from kpi_reconciliation k
join trust_scorecard s on s.metric = k.metric and s.source = k.source;


-- ===== checks =====
-- 12. each check counts problems, 0 problems = pass. nothing is exported if any check fails
-- grain = no duplicate keys, link = every fact finds its dimension, total = gold adds up to nna and aum

create or replace table gold_checks as
with cte1 as (
-- grain
select 'grain' as kind, 'one row per transaction' as check_name, count(*) - count(distinct txn_id) as problems
from gold_fct_transaction
union all select 'grain', 'one row per holding', count(*) - count(distinct (as_of_date, account_number, symbol))
from gold_fct_holding_snapshot
union all select 'grain', 'one row per advisor period', count(*) - count(distinct (client_id, effective_from))
from gold_dim_advisor_history
union all select 'grain', 'advisor join added no rows',
       (select count(*) from gold_fct_transaction)
     - (select count(*) from transactions t join accounts a using (account_number) where t.use_in_reporting = true)
-- links
union all select 'link', 'transaction accounts found', count(*)
from gold_fct_transaction f left join gold_dim_account d using (account_number) where d.account_number is null
union all select 'link', 'transaction dates found', count(*)
from gold_fct_transaction f left join gold_dim_date d on d.date = f.txn_date where d.date is null
union all select 'link', 'transaction types found', count(*)
from gold_fct_transaction f left join gold_dim_txn_type d using (txn_type) where d.txn_type is null
union all select 'link', 'holding funds found', count(*)
from gold_fct_holding_snapshot f left join gold_dim_security d using (symbol) where d.symbol is null
union all select 'link', 'holding accounts found', count(*)
from gold_fct_holding_snapshot f left join gold_dim_account d using (account_number) where d.account_number is null
union all select 'link', 'account holders found', count(*)
from gold_bridge_account_holder b left join gold_dim_client d using (client_id) where d.client_id is null
-- totals
union all select 'total', 'gold nna = monthly nna', count(*)
from (select f.report_month, round(sum(f.amount_cad), 2) as v
      from gold_fct_transaction f join gold_dim_txn_type d using (txn_type)
      where d.in_nna and f.report_month between '2025-10' and '2026-03'
      group by f.report_month) x
join gold_fct_nna_monthly m using (report_month) where x.v <> m.nna
union all select 'total', 'gold aum = monthly aum', count(*)
from (select as_of_date, round(sum(value_cad), 2) as v from gold_fct_holding_snapshot group by as_of_date) x
join gold_fct_aum_monthly m using (as_of_date) where x.v <> m.aum
)
select kind, check_name, problems, case when problems = 0 then 'PASS' else 'FAIL' end as status
from cte1;
