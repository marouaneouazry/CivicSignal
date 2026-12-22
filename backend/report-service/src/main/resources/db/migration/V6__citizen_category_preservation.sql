ALTER TABLE report.reports
    ADD COLUMN citizen_category_code varchar(64) REFERENCES report.categories (code);

-- Backfill existing reports so citizen-selected category stays preserved separately from staff validation.
UPDATE report.reports
SET citizen_category_code = category_code
WHERE citizen_category_code IS NULL AND category_code IS NOT NULL;
