package ma.civicsignal.reportservice.dto;

import jakarta.validation.constraints.DecimalMax;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.math.BigDecimal;

public record SubmitReport(
        @NotBlank @Size(max = 1000) String description,
        @NotNull @DecimalMin("-90") @DecimalMax("90") BigDecimal latitude,
        @NotNull @DecimalMin("-180") @DecimalMax("180") BigDecimal longitude,
        @Size(max = 64) @Pattern(regexp = "[A-Z][A-Z0-9_]*") String categoryCode,
        Boolean externalAiConsent) {
    public SubmitReport(String description, BigDecimal latitude, BigDecimal longitude, String categoryCode) {
        this(description, latitude, longitude, categoryCode, null);
    }

    public SubmitReport {
        if (description != null) {
            description = description.strip();
        }
    }
}
