package ma.civicsignal.reportservice.config;

import com.nimbusds.jose.jwk.RSAKey;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.annotation.Order;
import org.springframework.http.HttpMethod;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.oauth2.core.OAuth2Error;
import org.springframework.security.oauth2.core.OAuth2TokenValidatorResult;
import org.springframework.security.oauth2.jose.jws.SignatureAlgorithm;
import org.springframework.security.oauth2.jwt.JwtAudienceValidator;
import org.springframework.security.oauth2.jwt.JwtTimestampValidator;
import org.springframework.security.oauth2.jwt.JwtValidators;
import org.springframework.security.oauth2.jwt.NimbusJwtDecoder;
import org.springframework.security.web.SecurityFilterChain;

/** Independent internal AI machine-token trust boundary for GET /reports/nearby; user JWTs never authorize this route. */
@Configuration(proxyBeanMethods = false)
@ConditionalOnProperty(name = "civicsignal.ai-nearby.enabled", havingValue = "true")
public class AiWorkloadSecurity {
    public static final String ISSUER = "https://civicsignal.internal/ai";
    public static final String AUDIENCE = "civicsignal-report-ai";
    public static final String SUBJECT = "ai-service";
    public static final String SCOPE = "reports:nearby";

    @Bean
    @Order(1)
    SecurityFilterChain aiNearbyFilterChain(HttpSecurity http,
            @Value("${AI_WORKLOAD_PUBLIC_JWK_FILE:}") String keyFile) throws Exception {
        if (keyFile == null || keyFile.isBlank()) {
            throw new IllegalStateException("Configure AI_WORKLOAD_PUBLIC_JWK_FILE when civicsignal.ai-nearby.enabled=true");
        }
        var key = RSAKey.parse(Files.readString(Path.of(keyFile)));
        if (key.isPrivate() || key.getKeyID() == null || key.getKeyID().isBlank() || key.size() < 2048) {
            throw new IllegalStateException("Configure a dedicated 2048-bit+ RSA public JWK for AI workload");
        }
        var decoder = NimbusJwtDecoder.withPublicKey(key.toRSAPublicKey())
                .signatureAlgorithm(SignatureAlgorithm.RS256)
                .build();
        var timestamps = new JwtTimestampValidator(Duration.ofSeconds(5));
        timestamps.setAllowEmptyExpiryClaim(false);
        decoder.setJwtValidator(JwtValidators.createDefaultWithValidators(
                timestamps,
                new JwtAudienceValidator(AUDIENCE),
                jwt -> {
                    Instant issued = jwt.getIssuedAt(), expiry = jwt.getExpiresAt();
                    boolean valid = ISSUER.equals(jwt.getClaimAsString("iss"))
                            && java.util.List.of(AUDIENCE).equals(jwt.getAudience())
                            && SUBJECT.equals(jwt.getSubject())
                            && SCOPE.equals(jwt.getClaimAsString("scope"))
                            && key.getKeyID().equals(jwt.getHeaders().get("kid"))
                            && issued != null && expiry != null
                            && !issued.isAfter(Instant.now().plusSeconds(5))
                            && expiry.isAfter(issued)
                            && !expiry.isAfter(issued.plusSeconds(60));
                    return valid ? OAuth2TokenValidatorResult.success()
                            : OAuth2TokenValidatorResult.failure(new OAuth2Error("invalid_token"));
                }));

        return http.securityMatcher("/reports/nearby")
                .csrf(AbstractHttpConfigurer::disable)
                .requestCache(AbstractHttpConfigurer::disable)
                .sessionManagement(s -> s.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .authorizeHttpRequests(a -> a.requestMatchers(HttpMethod.GET, "/reports/nearby").authenticated()
                        .anyRequest().denyAll())
                .oauth2ResourceServer(o -> o.jwt(j -> j.decoder(decoder)))
                .build();
    }
}
