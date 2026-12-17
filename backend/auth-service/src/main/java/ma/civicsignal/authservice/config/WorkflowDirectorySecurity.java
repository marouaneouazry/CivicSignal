package ma.civicsignal.authservice.config;

import com.nimbusds.jose.jwk.RSAKey;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.autoconfigure.condition.ConditionalOnWebApplication;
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

/** Independent machine-token trust boundary; user JWTs never authorize this route. */
@Configuration(proxyBeanMethods = false)
@ConditionalOnWebApplication(type = ConditionalOnWebApplication.Type.SERVLET)
@ConditionalOnProperty(name = "civicsignal.workflow-directory.enabled", havingValue = "true")
public class WorkflowDirectorySecurity {
    @Bean
    @Order(1)
    SecurityFilterChain workflowDirectoryFilterChain(HttpSecurity http,
            @Value("${WORKFLOW_DIRECTORY_PUBLIC_JWK_FILE:}") String keyFile) throws Exception {
        var key = RSAKey.parse(Files.readString(Path.of(keyFile)));
        if (key.isPrivate() || key.getKeyID() == null || key.getKeyID().isBlank() || key.size() < 2048)
            throw new IllegalStateException("Configure a dedicated RSA public JWK for Workflow directory");
        var decoder = NimbusJwtDecoder.withPublicKey(key.toRSAPublicKey()).signatureAlgorithm(SignatureAlgorithm.RS256).build();
        var timestamps = new JwtTimestampValidator(Duration.ofSeconds(5));
        timestamps.setAllowEmptyExpiryClaim(false);
        decoder.setJwtValidator(JwtValidators.createDefaultWithValidators(timestamps,
                new JwtAudienceValidator("civicsignal-auth-directory"), jwt -> {
                    Instant issued = jwt.getIssuedAt(), expiry = jwt.getExpiresAt();
                    boolean valid = "https://civicsignal.internal/workflow".equals(jwt.getClaimAsString("iss"))
                            && java.util.List.of("civicsignal-auth-directory").equals(jwt.getAudience())
                            && "workflow-service".equals(jwt.getSubject())
                            && "staff:read".equals(jwt.getClaimAsString("scope"))
                            && key.getKeyID().equals(jwt.getHeaders().get("kid"))
                            && issued != null && expiry != null && !issued.isAfter(Instant.now().plusSeconds(5))
                            && expiry.isAfter(issued) && !expiry.isAfter(issued.plusSeconds(60));
                    return valid ? OAuth2TokenValidatorResult.success()
                            : OAuth2TokenValidatorResult.failure(new OAuth2Error("invalid_token"));
                }));
        return http.securityMatcher("/internal/workflow/staff/**")
                .csrf(AbstractHttpConfigurer::disable).requestCache(AbstractHttpConfigurer::disable)
                .sessionManagement(s -> s.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .authorizeHttpRequests(a -> a.requestMatchers(HttpMethod.GET, "/internal/workflow/staff/{id}").authenticated()
                        .requestMatchers(HttpMethod.POST, "/internal/workflow/staff/eligible-agents").authenticated()
                        .anyRequest().denyAll())
                .oauth2ResourceServer(o -> o.jwt(j -> j.decoder(decoder))).build();
    }
}
