-- Macro series with the date each value was known ({macro_dir} is replaced at build time).

CREATE OR REPLACE VIEW unemployment AS
SELECT * FROM read_csv('{macro_dir}/unemployment.csv', header = true);

CREATE OR REPLACE VIEW hpi_usa_monthly AS
SELECT * FROM read_csv('{macro_dir}/hpi_usa_monthly.csv', header = true);

CREATE OR REPLACE VIEW hpi_state_quarterly AS
SELECT * FROM read_csv('{macro_dir}/hpi_state_quarterly.csv', header = true);
