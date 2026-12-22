-- Typed views over the raw (all-text) Parquet files.
-- Missing-value codes follow the General User Guide, Release 48: they become NULL here.
-- {parquet_dir} is replaced by perdida_esperada.db.build_database().

CREATE OR REPLACE MACRO int_or_null(x, code) AS
    CASE WHEN TRY_CAST(trim(x) AS INTEGER) = code THEN NULL
         ELSE TRY_CAST(trim(x) AS INTEGER) END;

CREATE OR REPLACE MACRO str_or_null(x, code) AS
    CASE WHEN x IS NULL OR trim(x) = '' OR trim(x) = code THEN NULL ELSE trim(x) END;

CREATE OR REPLACE MACRO yyyymm(x) AS
    CAST(try_strptime(trim(x), '%Y%m') AS DATE);

CREATE OR REPLACE MACRO amount(x) AS
    TRY_CAST(trim(x) AS DOUBLE);

CREATE OR REPLACE VIEW origination_raw AS
SELECT * FROM read_parquet('{parquet_dir}/origination/*.parquet');

CREATE OR REPLACE VIEW performance_raw AS
SELECT * FROM read_parquet('{parquet_dir}/performance/*.parquet');

CREATE OR REPLACE VIEW origination AS
SELECT
    vintage,
    trim(loan_id)                              AS loan_id,
    int_or_null(credit_score, 9999)            AS credit_score,
    yyyymm(first_payment_date)                 AS first_payment_date,
    str_or_null(first_time_homebuyer, '9')     AS first_time_homebuyer,
    yyyymm(maturity_date)                      AS maturity_date,
    TRY_CAST(nullif(trim(msa), '') AS INTEGER) AS msa,
    int_or_null(mi_pct, 999)                   AS mi_pct,
    int_or_null(num_units, 99)                 AS num_units,
    str_or_null(occupancy, '9')                AS occupancy,
    int_or_null(cltv, 999)                     AS cltv,
    int_or_null(dti, 999)                      AS dti,
    amount(orig_upb)                           AS orig_upb,
    int_or_null(ltv, 999)                      AS ltv,
    amount(orig_rate)                          AS orig_rate,
    str_or_null(channel, '9')                  AS channel,
    str_or_null(prepayment_penalty, '')        AS prepayment_penalty,
    str_or_null(amortization_type, '')         AS amortization_type,
    str_or_null(state, '')                     AS state,
    str_or_null(property_type, '99')           AS property_type,
    str_or_null(postal_code, '000')            AS postal_code,
    str_or_null(loan_purpose, '9')             AS loan_purpose,
    TRY_CAST(trim(orig_term) AS INTEGER)       AS orig_term,
    int_or_null(num_borrowers, 99)             AS num_borrowers,
    str_or_null(seller_name, '')               AS seller_name,
    str_or_null(super_conforming, '')          AS super_conforming,
    str_or_null(pre_harp_loan_id, '')          AS pre_harp_loan_id,
    str_or_null(program_indicator, '9')        AS program_indicator,
    str_or_null(harp_indicator, '')            AS harp_indicator,
    int_or_null(valuation_method, 7)           AS valuation_method,
    str_or_null(interest_only, '')             AS interest_only,
    int_or_null(vantage_score, 9999)           AS vantage_score
FROM origination_raw;

CREATE OR REPLACE VIEW performance AS
SELECT
    vintage,
    trim(loan_id)                                  AS loan_id,
    yyyymm(period)                                 AS period,
    amount(current_upb)                            AS current_upb,
    str_or_null(delinquency_status, 'XX')          AS delinquency_status,
    TRY_CAST(trim(delinquency_status) AS INTEGER)  AS months_delinquent,
    trim(delinquency_status) = 'RA'                AS reo_acquisition,
    TRY_CAST(trim(loan_age) AS INTEGER)            AS loan_age,
    TRY_CAST(trim(months_to_maturity) AS INTEGER)  AS months_to_maturity,
    yyyymm(defect_settlement_date)                 AS defect_settlement_date,
    str_or_null(modification_flag, '')             AS modification_flag,
    str_or_null(zero_balance_code, '')             AS zero_balance_code,
    yyyymm(zero_balance_date)                      AS zero_balance_date,
    amount(current_rate)                           AS current_rate,
    amount(non_interest_bearing_upb)               AS non_interest_bearing_upb,
    yyyymm(ddlpi)                                  AS ddlpi,
    amount(mi_recoveries)                          AS mi_recoveries,
    amount(net_sale_proceeds)                      AS net_sale_proceeds,
    amount(non_mi_recoveries)                      AS non_mi_recoveries,
    amount(total_expenses)                         AS total_expenses,
    amount(legal_costs)                            AS legal_costs,
    amount(maintenance_costs)                      AS maintenance_costs,
    amount(taxes_insurance)                        AS taxes_insurance,
    amount(misc_expenses)                          AS misc_expenses,
    amount(actual_loss)                            AS actual_loss,
    amount(cum_modification_cost)                  AS cum_modification_cost,
    str_or_null(step_modification, '')             AS step_modification,
    str_or_null(payment_deferral, '')              AS payment_deferral,
    int_or_null(eltv, 999)                         AS eltv,
    amount(zero_balance_removal_upb)               AS zero_balance_removal_upb,
    amount(delinquent_accrued_interest)            AS delinquent_accrued_interest,
    str_or_null(disaster_delinquency, '')          AS disaster_delinquency,
    str_or_null(borrower_assistance, '')           AS borrower_assistance,
    amount(current_mod_cost)                       AS current_mod_cost,
    -- Stored only where it is not derivable (see ingest.drop_derivable_upb).
    CASE WHEN interest_bearing_upb_exception IS NULL
         THEN amount(current_upb) - coalesce(amount(non_interest_bearing_upb), 0)
         ELSE amount(interest_bearing_upb_exception) END AS interest_bearing_upb,
    str_or_null(mi_cancellation, '7')              AS mi_cancellation,
    str_or_null(servicer_name, '')                 AS servicer_name,
    amount(cramdown_costs)                         AS cramdown_costs
FROM performance_raw;
