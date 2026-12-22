-- One row per loan of vintage $vintage with the dates of its first default and of its exit.
-- Default event as in snapshot_outcomes.sql (config/assumptions.yaml, definitions).
-- Age is counted from the first payment date (age 1 = first payment month), not from loan_age,
-- which changes definition in October 2025 (docs/datos.md).

WITH o AS (
    SELECT loan_id, vintage, first_payment_date, orig_upb, orig_rate, credit_score, ltv, state
    FROM origination
    WHERE vintage = $vintage AND orig_term = $term
),
p AS (
    SELECT p.loan_id, p.period, p.current_upb, p.months_delinquent, p.zero_balance_code,
           p.zero_balance_removal_upb, p.actual_loss, p.delinquent_accrued_interest,
           (p.months_delinquent >= 3
               AND coalesce(p.disaster_delinquency, '') <> 'Y'
               AND coalesce(p.borrower_assistance, '') <> 'F')
           OR coalesce(p.reo_acquisition, false)
           OR p.zero_balance_code IN $default_codes AS is_default,
           lag(p.current_upb) OVER (PARTITION BY p.loan_id ORDER BY p.period) AS prev_upb
    FROM performance p
    WHERE p.vintage = $vintage
)
SELECT o.loan_id, o.vintage, o.first_payment_date, o.orig_upb, o.orig_rate, o.credit_score,
       o.ltv, o.state,
       min(p.period) FILTER (WHERE p.is_default) AS default_period,
       -- first default after the first cut-off (out-of-time check of a cohort alive then)
       min(p.period) FILTER (WHERE p.is_default AND p.period > CAST($cut1 AS DATE))
           AS default_after_cut1,
       -- balance at default; the REO or zero balance row may already show 0
       arg_min(coalesce(nullif(p.current_upb, 0), p.zero_balance_removal_upb, p.prev_upb),
               p.period) FILTER (WHERE p.is_default) AS upb_at_default,
       max(p.period) AS last_period,
       arg_max(p.months_delinquent, p.period) AS last_months_delinquent,
       -- last status reported on or before each resolution cut-off (LGD cures)
       arg_max(p.months_delinquent, p.period) FILTER (WHERE p.period <= CAST($cut1 AS DATE))
           AS months_delinquent_cut1,
       arg_max(p.months_delinquent, p.period) FILTER (WHERE p.period <= CAST($cut2 AS DATE))
           AS months_delinquent_cut2,
       arg_max(p.zero_balance_code, p.period) FILTER (WHERE p.zero_balance_code IS NOT NULL)
           AS zb_code,
       min(p.period) FILTER (WHERE p.zero_balance_code IS NOT NULL) AS zb_period,
       arg_max(p.actual_loss, p.period) FILTER (WHERE p.actual_loss IS NOT NULL) AS actual_loss,
       arg_max(p.zero_balance_removal_upb, p.period)
           FILTER (WHERE p.zero_balance_removal_upb IS NOT NULL) AS removal_upb,
       arg_max(p.delinquent_accrued_interest, p.period)
           FILTER (WHERE p.delinquent_accrued_interest IS NOT NULL) AS accrued_interest
FROM o JOIN p USING (loan_id)
GROUP BY ALL
