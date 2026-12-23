-- Additive informed-permission metadata for controlled academic automatic external AI testing.
-- Defaults to false/NULL so all historical and declined reports remain strictly local-only.
ALTER TABLE report.reports
    ADD COLUMN IF NOT EXISTS external_ai_consent boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS external_ai_consent_basis varchar(48);
