package ma.civicsignal.workflowservice.config;

import com.nimbusds.jose.jwk.RSAKey;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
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
import org.springframework.security.oauth2.jwt.JwtTimestampValidator;
import org.springframework.security.oauth2.jwt.JwtValidators;
import org.springframework.security.oauth2.jwt.NimbusJwtDecoder;
import org.springframework.security.web.SecurityFilterChain;

@Configuration(proxyBeanMethods = false)
@ConditionalOnProperty(name = "civicsignal.eligibility.enabled", havingValue = "true")
public class EligibilitySecurity {
    @Bean
    @Order(1)
    SecurityFilterChain authEligibilitySecurity(HttpSecurity http,
            @Value("${AUTH_ELIGIBILITY_PUBLIC_JWK_FILE:}") String keyFile) throws Exception {
        if (keyFile.isBlank()) throw new IllegalStateException("Configure AUTH_ELIGIBILITY_PUBLIC_JWK_FILE");
        var key = RSAKey.parse(Files.readString(Path.of(keyFile)));
        if (key.isPrivate() || key.size() < 2048 || key.getKeyID() == null || key.getKeyID().isBlank()) {
            throw new IllegalStateException("Configure a dedicated RSA public JWK for Auth eligibility");
        }
        var decoder = NimbusJwtDecoder.withPublicKey(key.toRSAPublicKey()).signatureAlgorithm(SignatureAlgorithm.RS256).build();
        var timestamps = new JwtTimestampValidator(Duration.ofSeconds(5));
        timestamps.setAllowEmptyExpiryClaim(false);
        decoder.setJwtValidator(JwtValidators.createDefaultWithValidators(timestamps, jwt -> {
            var issued = jwt.getIssuedAt();
            var expires = jwt.getExpiresAt();
            boolean valid = "https://civicsignal.internal/auth".equals(jwt.getClaimAsString("iss"))
                    && "auth-service".equals(jwt.getSubject())
                    && List.of("civicsignal-workflow-eligibility").equals(jwt.getAudience())
                    && "staff-eligibility:write".equals(jwt.getClaimAsString("scope"))
                    && key.getKeyID().equals(jwt.getHeaders().get("kid"))
                    && jwt.getId() != null && !jwt.getId().isBlank()
                    && issued != null && expires != null && !issued.isAfter(Instant.now().plusSeconds(5))
                    && expires.isAfter(issued) && !expires.isAfter(issued.plusSeconds(60));
            return valid ? OAuth2TokenValidatorResult.success()
                    : OAuth2TokenValidatorResult.failure(new OAuth2Error("invalid_token"));
        }));
        return http.securityMatcher("/internal/auth/eligibility/**")
                .csrf(AbstractHttpConfigurer::disable).requestCache(AbstractHttpConfigurer::disable)
                .sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .authorizeHttpRequests(routes -> routes
                        .requestMatchers(HttpMethod.GET, "/internal/auth/eligibility/{id}").authenticated()
                        .requestMatchers(HttpMethod.PUT, "/internal/auth/eligibility/{id}",
                                "/internal/auth/eligibility/{id}/outcome").authenticated()
                        .anyRequest().denyAll())
                .oauth2ResourceServer(resources -> resources.jwt(jwt -> jwt.decoder(decoder))).build();
    }
}
