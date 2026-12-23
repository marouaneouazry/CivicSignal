package ma.civicsignal.workflowservice.config;

import static org.springframework.http.HttpMethod.*;

import jakarta.servlet.DispatcherType;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.time.Duration;
import java.util.Collection;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.oauth2.core.OAuth2Error;
import org.springframework.security.oauth2.core.OAuth2TokenValidatorResult;
import org.springframework.security.oauth2.jose.jws.SignatureAlgorithm;
import org.springframework.security.oauth2.jwt.JwtAudienceValidator;
import org.springframework.security.oauth2.jwt.JwtClaimValidator;
import org.springframework.security.oauth2.jwt.JwtIssuerValidator;
import org.springframework.security.oauth2.jwt.JwtTimestampValidator;
import org.springframework.security.oauth2.jwt.JwtValidators;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationConverter;
import org.springframework.security.oauth2.server.resource.authentication.JwtGrantedAuthoritiesConverter;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.security.oauth2.jwt.NimbusJwtDecoder;
import org.springframework.security.oauth2.server.resource.web.DefaultBearerTokenResolver;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.servlet.util.matcher.PathPatternRequestMatcher;
import org.springframework.security.web.util.matcher.OrRequestMatcher;
import tools.jackson.databind.json.JsonMapper;

@Configuration(proxyBeanMethods = false)
public class ApiAuthorizationConfiguration {
    private static final Set<String> ROLES = Set.of("CITIZEN", "MANAGER", "AGENT", "ADMIN");
    private static final Pattern SUBJECT = Pattern.compile(
            "(?i)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}");

    @Bean
    JwtDecoder apiJwtDecoder(@Value("${AUTH_JWKS_URI:http://127.0.0.1:8081/.well-known/jwks.json}") String jwksUri,
                            @Value("${AUTH_JWT_ISSUER:http://localhost:8080/api/auth}") String issuer,
                            @Value("${AUTH_JWT_AUDIENCE:civicsignal-api}") String audience) {
        var decoder = NimbusJwtDecoder.withJwkSetUri(jwksUri).jwsAlgorithm(SignatureAlgorithm.RS256).build();

        var timestamps = new JwtTimestampValidator(Duration.ofSeconds(30));
        timestamps.setAllowEmptyExpiryClaim(false);
        decoder.setJwtValidator(JwtValidators.createDefaultWithValidators(
                timestamps, new JwtIssuerValidator(issuer), new JwtAudienceValidator(audience),
                new JwtClaimValidator<String>("sub", subject -> subject != null && SUBJECT.matcher(subject).matches()),
                new JwtClaimValidator<Object>("roles", roles -> roles instanceof Collection<?> values && !values.isEmpty()
                        && values.stream().allMatch(role -> role instanceof String name && ROLES.contains(name))),
                jwt -> jwt.getHeaders().get("kid") instanceof String id && !id.isBlank()
                        ? OAuth2TokenValidatorResult.success()
                        : OAuth2TokenValidatorResult.failure(new OAuth2Error("invalid_token"))));
        return decoder;
    }

    @Bean
    SecurityFilterChain apiSecurity(HttpSecurity http, JsonMapper json) throws Exception {
        var paths = PathPatternRequestMatcher.withDefaults();
        var publicRequests = new OrRequestMatcher(paths.matcher(GET, "/actuator/health"),
                paths.matcher(GET, "/actuator/info"));
        var bearer = new DefaultBearerTokenResolver();
        var authorities = new JwtGrantedAuthoritiesConverter();
        authorities.setAuthoritiesClaimName("roles");
        authorities.setAuthorityPrefix("ROLE_");
        var converter = new JwtAuthenticationConverter();
        converter.setJwtGrantedAuthoritiesConverter(authorities);

        return http
                .csrf(AbstractHttpConfigurer::disable)
                .logout(AbstractHttpConfigurer::disable)
                .requestCache(AbstractHttpConfigurer::disable)
                .sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .exceptionHandling(errors -> errors
                        .authenticationEntryPoint((request, response, error) -> problem(request, response, json, HttpStatus.UNAUTHORIZED))
                        .accessDeniedHandler((request, response, error) -> problem(request, response, json, HttpStatus.FORBIDDEN)))
                .authorizeHttpRequests(routes -> routes.dispatcherTypeMatchers(DispatcherType.ERROR).permitAll()
                        .requestMatchers(publicRequests).permitAll()
                        .requestMatchers(GET, "/workflow/pending-validation", "/stats/dashboard", "/departments").hasAnyRole("MANAGER", "ADMIN")
                        .requestMatchers(GET, "/departments/my").hasAnyRole("AGENT", "MANAGER", "ADMIN")
                        .requestMatchers(GET, "/workflow/cases").hasAnyRole("MANAGER", "ADMIN", "AGENT")
                        .requestMatchers(POST, "/internal/workflow/report-map-scope").hasAnyRole("MANAGER", "ADMIN", "AGENT")
                        .requestMatchers(GET, "/workflow/cases/{id}/duplicates").hasAnyRole("MANAGER", "ADMIN")
                        .requestMatchers(GET, "/workflow/cases/{id}/external-ai-approval").hasAnyRole("MANAGER", "ADMIN")
                        .requestMatchers(POST, "/workflow/cases/{id}/external-ai-approval", "/workflow/cases/{id}/external-ai-reassessment").hasAnyRole("MANAGER", "ADMIN")
                        .requestMatchers(PUT, "/workflow/cases/{id}/validate").hasAnyRole("MANAGER", "ADMIN")
                        .requestMatchers(POST, "/workflow/cases/{id}/manual-review").hasAnyRole("MANAGER", "ADMIN")
                        .requestMatchers(POST, "/workflow/cases/{id}/assign", "/workflow/duplicates/{id}/merge", "/workflow/duplicates/{id}/dismiss").hasAnyRole("MANAGER", "ADMIN")
                        .requestMatchers(GET, "/workflow/my-assignments").hasRole("AGENT")
                        .requestMatchers(PUT, "/workflow/cases/{id}/status").hasAnyRole("AGENT", "MANAGER", "ADMIN")
                        .requestMatchers(POST, "/workflow/cases/{id}/comments").hasAnyRole("AGENT", "MANAGER", "ADMIN")
                        .requestMatchers(GET, "/workflow/cases/{id}/comments").hasAnyRole("AGENT", "MANAGER", "ADMIN")
                        .requestMatchers(POST, "/departments").hasRole("ADMIN")
                        .requestMatchers(PUT, "/departments/{id}").hasRole("ADMIN")
                        .requestMatchers(GET, "/departments/{id}/eligible-agents").hasAnyRole("MANAGER", "ADMIN")
                        .requestMatchers(GET, "/priority-rules").hasRole("ADMIN")
                        .requestMatchers(PUT, "/priority-rules").hasRole("ADMIN")
                        .requestMatchers(GET, "/swagger-ui.html", "/swagger-ui/**", "/v3/api-docs", "/v3/api-docs/**").hasRole("ADMIN")
                        .anyRequest().denyAll())
                .oauth2ResourceServer(resource -> resource
                        .bearerTokenResolver(request -> publicRequests.matches(request) ? null : bearer.resolve(request))
                        .authenticationEntryPoint((request, response, error) -> problem(request, response, json, HttpStatus.UNAUTHORIZED))
                        .jwt(jwt -> jwt.jwtAuthenticationConverter(converter)))
                .build();
    }

    private void problem(HttpServletRequest request, HttpServletResponse response, JsonMapper json,
                         HttpStatus status) throws IOException {
        boolean unauthenticated = status == HttpStatus.UNAUTHORIZED;
        response.setStatus(status.value());
        response.setContentType(MediaType.APPLICATION_PROBLEM_JSON_VALUE);
        response.setHeader(HttpHeaders.CACHE_CONTROL, "no-store");
        if (unauthenticated) {
            response.setHeader(HttpHeaders.WWW_AUTHENTICATE, "Bearer");
        }
        response.getOutputStream().write(json.writeValueAsBytes(Map.of(
                "type", "urn:civicsignal:problem:" + (unauthenticated ? "unauthenticated" : "forbidden"),
                "title", status.getReasonPhrase(), "status", status.value(),
                "detail", unauthenticated ? "A valid access token is required" : "Access is forbidden",
                "instance", request.getRequestURI(), "code", unauthenticated ? "UNAUTHENTICATED" : "FORBIDDEN",
                "traceId", UUID.randomUUID().toString())));
    }
}
