"""Column layout of the Freddie Mac Single-Family Loan-Level Dataset (Release 48).

Names follow the official header files (``file_headers_july_2026.zip``), in the same order,
converted to short snake_case. The files have no header row, so the order is the contract.
"""

from __future__ import annotations

# (snake_case name, official header) for the origination file: 31 fields.
ORIGINATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("credit_score", "CLASSIC FICO"),
    ("first_payment_date", "FIRST PAYMENT DATE"),
    ("first_time_homebuyer", "FIRST TIME HOMEBUYER INDICATOR"),
    ("maturity_date", "MATURITY DATE"),
    ("msa", "METROPOLITAN STATISTICAL AREA (MSA) OR METROPOLITAN DIVISION"),
    ("mi_pct", "MORTGAGE INSURANCE PERCENTAGE (MI %)"),
    ("num_units", "NUMBER OF UNITS"),
    ("occupancy", "OCCUPANCY STATUS"),
    ("cltv", "ORIGINAL COMBINED LOAN-TO-VALUE (CLTV)"),
    ("dti", "ORIGINAL DEBT-TO-INCOME (DTI) RATIO"),
    ("orig_upb", "ORIGINAL UPB"),
    ("ltv", "ORIGINAL LOAN-TO-VALUE (LTV)"),
    ("orig_rate", "ORIGINAL INTEREST RATE"),
    ("channel", "CHANNEL"),
    ("prepayment_penalty", "PREPAYMENT PENALTY INDICATOR"),
    ("amortization_type", "AMORTIZATION TYPE"),
    ("state", "PROPERTY STATE"),
    ("property_type", "PROPERTY TYPE"),
    ("postal_code", "POSTAL CODE"),
    ("loan_id", "LOAN IDENTIFIER"),
    ("loan_purpose", "LOAN PURPOSE"),
    ("orig_term", "ORIGINAL LOAN TERM"),
    ("num_borrowers", "NUMBER OF BORROWERS"),
    ("seller_name", "SELLER NAME"),
    ("super_conforming", "SUPER CONFORMING FLAG"),
    ("pre_harp_loan_id", "PRE-HARP LOAN SEQUENCE NUMBER"),
    ("program_indicator", "SPECIAL ELIGIBILITY PROGRAM"),
    ("harp_indicator", "HARP INDICATOR"),
    ("valuation_method", "PROPERTY VALUATION METHOD"),
    ("interest_only", "INTEREST ONLY (I/O) INDICATOR"),
    ("vantage_score", "VANTAGESCORE 4.0"),
)

# Monthly performance file: 35 fields.
PERFORMANCE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("loan_id", "LOAN IDENTIFIER"),
    ("period", "PERIOD"),
    ("current_upb", "CURRENT ACTUAL UPB"),
    ("delinquency_status", "CURRENT LOAN DELINQUENCY STATUS"),
    ("loan_age", "LOAN AGE"),
    ("months_to_maturity", "REMAINING MONTHS TO LEGAL MATURITY"),
    ("defect_settlement_date", "UNDERWRITING DEFECT AND MAJOR SERVICING DEFECT SETTLEMENT DATE"),
    ("modification_flag", "MODIFICATION FLAG"),
    ("zero_balance_code", "ZERO BALANCE CODE"),
    ("zero_balance_date", "ZERO BALANCE EFFECTIVE DATE"),
    ("current_rate", "CURRENT INTEREST RATE"),
    ("non_interest_bearing_upb", "CURRENT NON-INTEREST BEARING UPB"),
    ("ddlpi", "DUE DATE OF LAST PAID INSTALLMENT (DDLPI)"),
    ("mi_recoveries", "MI RECOVERIES"),
    ("net_sale_proceeds", "NET SALES PROCEEDS"),
    ("non_mi_recoveries", "NON MI RECOVERIES"),
    ("total_expenses", "TOTAL EXPENSES"),
    ("legal_costs", "LEGAL COSTS"),
    ("maintenance_costs", "MAINTENANCE AND PRESERVATION COSTS"),
    ("taxes_insurance", "TAXES AND INSURANCE"),
    ("misc_expenses", "MISCELLANEOUS EXPENSES"),
    ("actual_loss", "ACTUAL LOSS"),
    ("cum_modification_cost", "CUMULATIVE MODIFICATION COSTS"),
    ("step_modification", "INTEREST RATE STEP INDICATOR"),
    ("payment_deferral", "PAYMENT DEFERRAL FLAG"),
    ("eltv", "ESTIMATED LOAN-TO-VALUE (ELTV)"),
    ("zero_balance_removal_upb", "ZERO BALANCE REMOVAL UPB"),
    ("delinquent_accrued_interest", "DELINQUENT ACCRUED INTEREST"),
    ("disaster_delinquency", "DELINQUENCY DUE TO DISASTER"),
    ("borrower_assistance", "BORROWER ASSISTANCE PLAN"),
    ("current_mod_cost", "CURRENT PERIOD MODIFICATION COSTS"),
    ("interest_bearing_upb", "CURRENT INTEREST BEARING UPB"),
    ("mi_cancellation", "MORTGAGE INSURANCE CANCELLATION INDICATOR"),
    ("servicer_name", "SERVICER NAME"),
    ("cramdown_costs", "BANKRUPTCY CRAMDOWN COSTS"),
)


def names(columns: tuple[tuple[str, str], ...]) -> list[str]:
    """Return the snake_case column names in file order."""
    return [name for name, _ in columns]


def check_header(columns: tuple[tuple[str, str], ...], header_line: str) -> None:
    """Raise if an official pipe-delimited header line does not match the layout."""
    official = [h.strip() for h in header_line.strip().split("|")]
    expected = [h for _, h in columns]
    if official != expected:
        raise ValueError(f"Header mismatch: expected {expected}, got {official}")
