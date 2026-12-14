-- ai use: ai used for formatting the longer version of the code.

-- reconciliation between our numbers and finance/dashboard

-- 1. does our nna match finance, one row per month
create or replace table recon_nna_vs_finance as
select m.report_month, m.nna as nna_calculated, k.value as nna_finance,
       round(m.nna - k.value, 2) as difference,
       case when round(m.nna - k.value, 2) = 0 then 'MATCH' else 'DIFFERENT' end as result
from nna_monthly m
left join leadership_kpis k
       on k.metric = 'Net new assets' and k.source = 'Finance' and k.period = m.report_month
order by m.report_month;


-- 2. aum calculated three ways, to see which way finance and the dashboard used
--     just add up market_value, no currency conversion (this is what the dashboard did)
--     quantity x price, converted to cad, but nbus not fixed
--     our correct aum (converted to cad and nbus fixed)
create or replace table recon_aum_methods as
with cte1 as (
select h.as_of_date,
       round(sum(h.market_value), 2) as a_no_fx,
       round(sum(h.quantity * h.price * h.fx_rate), 2) as b_fx_no_split_fix,
       max(m.aum) as c_fx_and_split_fix
from month_end_holdings h
join aum_monthly m on m.as_of_date = h.as_of_date
where h.use_in_reporting = true
group by h.as_of_date
)
select c.as_of_date, c.a_no_fx, c.b_fx_no_split_fix, c.c_fx_and_split_fix,
       f.value as aum_finance, d.value as aum_dashboard,
       round(c.c_fx_and_split_fix - f.value, 2) as correct_minus_finance,
       round(c.a_no_fx - d.value, 2) as no_fx_minus_dashboard,
       round(c.c_fx_and_split_fix - d.value, 2) as correct_minus_dashboard
from cte1 c
left join leadership_kpis f on f.metric = 'AUM' and f.source = 'Finance'          and f.period = strftime(c.as_of_date, '%Y-%m-%d')
left join leadership_kpis d on d.metric = 'AUM' and d.source = 'Wealth dashboard' and d.period = strftime(c.as_of_date, '%Y-%m-%d')
order by c.as_of_date;


-- 3. our gross inflows next to the dashboard's gross new money 
create or replace table recon_gross_vs_dashboard as
with cte1 as (
select report_month as period, gross_inflows from nna_monthly
union all
select quarter, gross_inflows from nna_quarterly
)
select k.period, c.gross_inflows as our_gross_inflows, k.value as dashboard_gross,
       round(k.value - c.gross_inflows, 2) as difference
from leadership_kpis k
left join cte1 c on c.period = k.period
where k.metric = 'Gross new money' and k.source = 'Wealth dashboard'
order by length(k.period), k.period;            -- months first, then quarters


-- 4.  tried a few ways of adding up q1 and looked for the one that gives the dashboard's 2,904,551.75

-- try 1: our own gross inflows (clean deposits + transfers in, in cad, toronto month)  
select gross_inflows from nna_quarterly where quarter = '2026-Q1';

-- try 2: add up every amount as it is, plus and minus  
select round(sum(amount), 2) from transactions
where utc_month between '2026-01' and '2026-03';

-- try 3: add up every amount, ignoring the minus sign  
select round(sum(abs(amount)), 2) from transactions
where utc_month between '2026-01' and '2026-03';

-- try 4: add up only the positive amounts -> 12,015.87 too high 
select round(sum(amount), 2) from transactions
where amount > 0 and utc_month between '2026-01' and '2026-03';

-- try 5: add up only the positive amounts- dividends -> matches the dashboard  
select round(sum(amount), 2) from transactions
where amount > 0 and txn_type <> 'DIV' and utc_month between '2026-01' and '2026-03';

--     q1 bridge: start at dashboard,change one fix at a time and union all to match the finance number 
 
create or replace table recon_bridge_q1 as
with steps as (

-- the dashboard's number (every positive amount except dividends, by utc month)
select 0 as step, 'dashboard gross' as description, sum(amount) as amount from transactions
where amount > 0 and txn_type <> 'DIV' and utc_month between '2026-01' and '2026-03'

union all
-- transfers out were saved as positive, so the dashboard counted money leaving as money coming in
select 1, 'remove transfers out', -sum(amount) from transactions
where amount > 0 and txn_type = 'TFO' and utc_month between '2026-01' and '2026-03'

union all
-- internal transfers only move money between two northbeam accounts, so they are not new money
select 2, 'remove internal transfers', -sum(amount) from transactions
where amount > 0 and txn_type = 'ITR' and utc_month between '2026-01' and '2026-03'

union all
-- referral bonuses are northbeam's own money, not client money
select 3, 'remove bonuses', -sum(amount) from transactions
where amount > 0 and txn_type = 'BON' and utc_month between '2026-01' and '2026-03'

union all
-- one batch of deposits was loaded twice, take out the second copy
select 4, 'remove duplicates', -sum(amount) from transactions
where amount > 0 and txn_type in ('DEP','TFI') and utc_month between '2026-01' and '2026-03'
  and flags like '%duplicate_load%'

union all
-- test rows and an account that does not exist (skip ones already taken out as duplicates)
select 5, 'remove test rows', -sum(amount) from transactions
where amount > 0 and txn_type in ('DEP','TFI') and utc_month between '2026-01' and '2026-03'
  and (flags like '%test_record%' or flags like '%unknown_account%')
  and flags not like '%duplicate_load%'

union all
-- some deposits were in us dollars; the dashboard added them as if they were canadian dollars
select 6, 'convert usd to cad', sum(signed_amount * fx_rate) - sum(amount) from transactions
where use_in_reporting = true and txn_type in ('DEP','TFI') and utc_month between '2026-01' and '2026-03'

union all
-- two deposits land in a different quarter in toronto time than in utc time; put them in the right one
select 7, 'use toronto month',
       sum(case when report_month between '2026-01' and '2026-03' then signed_amount * fx_rate
                else -signed_amount * fx_rate end) from transactions
where use_in_reporting = true and txn_type in ('DEP','TFI')
  and (utc_month between '2026-01' and '2026-03') <> (report_month between '2026-01' and '2026-03')

union all
-- gross only counts money coming in; take away the money that really went out to get nna
select 8, 'subtract money out', sum(signed_amount * fx_rate) from transactions
where use_in_reporting = true and txn_type in ('WDR','TFO') and report_month between '2026-01' and '2026-03'
)
select step, description, round(amount, 2) as amount,
       round(sum(amount) over (order by step), 2) as running_total,
       case step when 7 then 'our gross' when 8 then 'our nna' else '' end as note
from steps
order by step;


--     q1 bridge(AUM): start at dashboard,change one fix at a time and union all to match the finance number 
create or replace table recon_bridge_aum as
with steps as (

-- step 0: the dashboard's aum
select period, 0 as step, 'dashboard aum' as description, value as amount
from leadership_kpis
where metric = 'AUM' and source = 'Wealth dashboard'

union all
--  market_value in the file is already rounded to cents; use the exact quantity x price (only cents change)
select strftime(as_of_date, '%Y-%m-%d'), 1, 'exact qty x price',
       sum(quantity * price) - sum(market_value)
from month_end_holdings
where use_in_reporting = true
group by as_of_date

union all
-- use the price fixed for the missed split (only nbus on 31 jan has a split factor, so only january changes)
select strftime(as_of_date, '%Y-%m-%d'), 2, 'fix nbus split',
       sum(value_local) - sum(quantity * price)
from aum_positions
group by as_of_date

union all
-- turn us dollar holdings into canadian dollars (canadian holdings do not change)
select strftime(as_of_date, '%Y-%m-%d'), 3, 'convert usd to cad', sum(value_cad) - sum(value_local)
from aum_positions
group by as_of_date
)
select m.as_of_date, s.step, s.description, round(s.amount, 2) as amount,
       round(sum(s.amount) over (partition by s.period order by s.step), 2) as running_total,
       case when s.step = 3 then m.aum end as real_aum
from steps s
join aum_monthly m on strftime(m.as_of_date, '%Y-%m-%d') = s.period
order by m.as_of_date, s.step;


-- 5. final checks
create or replace table recon_checks as
with cte1 as (
-- nna checks
select 'NNA' as area, 'no duplicate txn ids' as check_name, count(*) - count(distinct txn_id) as problems
from transactions where use_in_reporting = true
union all
select 'NNA', 'signs are right', count(*)
from nna_base where (direction = 'inflow' and amount_cad <= 0) or (direction = 'outflow' and amount_cad >= 0)
union all
select 'NNA', 'internal transfers net to 0', count(*)
from (select report_month, sum(signed_amount * fx_rate) as net
      from transactions where use_in_reporting = true and txn_type = 'ITR' group by report_month)
where abs(net) > 0.005
union all
select 'NNA', 'no missing amount or fx rate', count(*)
from transactions where use_in_reporting = true and (signed_amount is null or fx_rate is null)
union all
select 'NNA', 'only nna types in nna', count(*) from nna_base where txn_type not in ('DEP','TFI','WDR','TFO')
union all
select 'NNA', 'all 6 months there', 6 - count(*) from nna_monthly
union all
select 'NNA', 'nna matches finance', count(*)
from recon_nna_vs_finance where difference <> 0 or nna_finance is null
union all
select 'NNA', 'q1 bridge ends at nna', count(*)
from recon_bridge_q1 where step = 8 and running_total <> (select nna from nna_quarterly where quarter = '2026-Q1')
union all
-- the dashboard's rule (positive amounts, no dividends, utc month) gives its number in every month and quarter
select 'NNA', 'dashboard rule matches dashboard', count(*)
from (select utc_month as period, sum(amount) as v
      from transactions where amount > 0 and txn_type <> 'DIV' group by utc_month
      union all
      select case when right(utc_month, 2) in ('01','02','03') then left(utc_month, 4) || '-Q1'
                  when right(utc_month, 2) in ('04','05','06') then left(utc_month, 4) || '-Q2'
                  when right(utc_month, 2) in ('07','08','09') then left(utc_month, 4) || '-Q3'
                  else left(utc_month, 4) || '-Q4' end, sum(amount)
      from transactions where amount > 0 and txn_type <> 'DIV' group by 1) r
right join leadership_kpis k on k.period = r.period
where k.metric = 'Gross new money' and k.source = 'Wealth dashboard' and (r.v is null or round(r.v - k.value, 2) <> 0)


-- aum checks
union all
select 'AUM', 'one row per holding', count(*) - count(distinct (as_of_date, account_number, symbol))
from month_end_holdings where use_in_reporting = true
union all
select 'AUM', 'usd holdings have fx rate', count(*)
from month_end_holdings where use_in_reporting = true and currency = 'USD' and (fx_rate is null or fx_rate <= 1)
union all
select 'AUM', 'cad holdings use rate 1', count(*)
from month_end_holdings where use_in_reporting = true and currency = 'CAD' and fx_rate <> 1
union all
-- after the split fix, no fund's value should jump or drop more than 3 times in one month
select 'AUM', 'no fund jumps 3x after split fix', count(*)
from (select symbol, as_of_date, sum(value_local) as v,
             lag(sum(value_local)) over (partition by symbol order by as_of_date) as prev_v
      from aum_positions group by symbol, as_of_date)
where prev_v is not null and (v / prev_v > 3 or v / prev_v < 1.0 / 3)
union all
select 'AUM', 'no holdings after close', count(*)
from month_end_holdings where use_in_reporting = true and close_date is not null and as_of_date > close_date
union all
select 'AUM', 'all 4 month-ends there', 4 - count(*) from aum_monthly
union all
select 'AUM', 'aum matches finance', count(*)
from recon_aum_methods where correct_minus_finance <> 0 or aum_finance is null
union all
select 'AUM', 'dashboard aum reproduced', count(*)
from recon_aum_methods where no_fx_minus_dashboard <> 0 or aum_dashboard is null
union all
select 'AUM', 'aum bridge ends at aum', count(*)
from recon_bridge_aum where step = 3 and running_total <> real_aum
)
select area, check_name, problems, case when problems = 0 then 'PASS' else 'FAIL' end as status
from cte1;


-- leadership kpis vs calculated compare
create or replace table kpi_reconciliation as
with cte1 as (
select 'Net new assets' as metric, report_month as period, nna as calculated from nna_monthly
union all select 'Gross new money', report_month, gross_inflows from nna_monthly
union all select 'Gross new money', quarter, gross_inflows from nna_quarterly
union all select 'AUM', strftime(as_of_date, '%Y-%m-%d'), aum from aum_monthly
union all select 'Average balance per funded account', strftime(as_of_date, '%Y-%m-%d'), avg_balance_per_funded_account from aum_monthly
)
select k.metric, k.source, k.period, k.value as reported, c.calculated, round(k.value - c.calculated, 2) as difference
from leadership_kpis k
left join cte1 c on c.metric = k.metric and c.period = k.period
order by k.metric, k.source, length(k.period), k.period;


-- trust scorecard
create or replace table trust_scorecard as
select metric, source, count(*) as periods_compared, max(abs(difference)) as largest_difference,
       case when max(abs(difference)) < 0.005 then 'TRUST' else 'DO NOT USE' end as verdict,
       case when max(abs(difference)) < 0.005 then 'matches to the cent'
            when metric = 'Gross new money'   then 'counts money out as money in, no fx'
            when metric = 'AUM'               then 'no fx, missed nbus split'
            else 'does not match' end as reason
from kpi_reconciliation
group by metric, source
order by verdict desc, metric, source;
