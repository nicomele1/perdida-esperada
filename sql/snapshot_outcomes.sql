-- Loans observed at one cut-off date ($snapshot) and their outcome in the next $horizon months.
-- Eligibility uses only what is known at the cut-off; the outcome uses only later months.
-- Default event (config/assumptions.yaml, definitions): 90+ days past due unless flagged as
-- disaster-related or in forbearance, REO acquisition, or a credit-event zero balance code.

WITH base AS (
    SELECT p.loan_id, p.vintage, p.current_upb, p.months_delinquent,
           datediff('month', o.first_payment_date, p.period) + 1 AS age_months
    FROM performance p
    JOIN origination o USING (loan_id)
    WHERE p.period = CAST($snapshot AS DATE)
      AND o.orig_term = $term
      AND p.zero_balance_code IS NULL
      AND NOT coalesce(p.reo_acquisition, false)
      AND coalesce(p.months_delinquent, 0) < 3
      AND p.period >= o.first_payment_date
),
window_rows AS (
    SELECT loan_id,
           (months_delinquent >= 3
               AND coalesce(disaster_delinquency, '') <> 'Y'
               AND coalesce(borrower_assistance, '') <> 'F')
           OR coalesce(reo_acquisition, false)
           OR zero_balance_code IN $default_codes AS is_default,
           zero_balance_code IN $prepay_codes AS is_prepay,
           zero_balance_code IN $censor_codes AS is_censor
    FROM performance
    WHERE period > CAST($snapshot AS DATE)
      AND period <= CAST($snapshot AS DATE) + to_months($horizon)
      AND loan_id IN (SELECT loan_id FROM base)
),
outcome AS (
    SELECT loan_id,
           bool_or(is_default) AS default_event,
           bool_or(is_prepay) AS prepay_event,
           bool_or(is_censor) AS censor_event
    FROM window_rows GROUP BY 1
)
SELECT CAST($snapshot AS DATE) AS snapshot, b.*,
       coalesce(o.default_event, false) AS default_12m,
       coalesce(o.prepay_event, false) AND NOT coalesce(o.default_event, false) AS prepay_12m,
       coalesce(o.censor_event, false) AND NOT coalesce(o.default_event, false) AS censored_12m
FROM base b LEFT JOIN outcome o USING (loan_id)
