package ma.civicsignal.authservice.config;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import java.util.List;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.core.io.Resource;
import org.springframework.validation.annotation.Validated;

@Validated
@ConfigurationProperties("civicsignal.auth")
public record AuthProperties(
        @NotNull Resource privateKey,
        List<Resource> retiredPublicKeys,
        @NotBlank String issuer,
        @NotBlank String audience,
        @NotEmpty List<@NotBlank String> allowedOrigins,
        boolean secureCookie) {
    public AuthProperties {
        retiredPublicKeys = retiredPublicKeys == null ? List.of() : List.copyOf(retiredPublicKeys);
    }
}
