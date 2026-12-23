package ma.civicsignal.apigateway.config;

import static org.springframework.http.HttpMethod.*;
import static org.springframework.security.web.server.util.matcher.ServerWebExchangeMatchers.*;

import java.time.Duration;
import java.util.Arrays;
import java.util.Collection;
import java.util.List;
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
import org.springframework.security.config.web.server.ServerHttpSecurity;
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
import org.springframework.security.oauth2.jwt.NimbusReactiveJwtDecoder;
import org.springframework.security.oauth2.jwt.ReactiveJwtDecoder;
import org.springframework.security.oauth2.server.resource.authentication.ReactiveJwtAuthenticationConverterAdapter;
import org.springframework.security.oauth2.server.resource.web.server.authentication.ServerBearerTokenAuthenticationConverter;
import org.springframework.security.web.server.SecurityWebFilterChain;
import org.springframework.security.web.server.context.NoOpServerSecurityContextRepository;
import org.springframework.security.web.server.savedrequest.NoOpServerRequestCache;
import org.springframework.web.cors.CorsConfiguration;
import org.springframework.web.cors.reactive.UrlBasedCorsConfigurationSource;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Mono;
import tools.jackson.databind.json.JsonMapper;

@Configuration(proxyBeanMethods = false)
public class GatewayAuthorizationConfiguration {
    private static final Set<String> ROLES = Set.of("CITIZEN", "MANAGER", "AGENT", "ADMIN");
    private static final Pattern SUBJECT = Pattern.compile(
            "(?i)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}");

    @Bean
    ReactiveJwtDecoder gatewayJwtDecoder(
            @Value("${AUTH_JWKS_URI:http://127.0.0.1:8081/.well-known/jwks.json}") String jwksUri,
            @Value("${AUTH_JWT_ISSUER:http://localhost:8080/api/auth}") String issuer,
            @Value("${AUTH_JWT_AUDIENCE:civicsignal-api}") String audience) {
        var decoder = NimbusReactiveJwtDecoder.withJwkSetUri(jwksUri).jwsAlgorithm(SignatureAlgorithm.RS256).build();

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
    SecurityWebFilterChain gatewaySecurity(ServerHttpSecurity http, JsonMapper json,
            @Value("${AUTH_ALLOWED_ORIGINS:http://localhost:4200,http://localhost:4201}") String allowedOrigins) {
        var publicRoutes = matchers(pathMatchers(GET, "/actuator/health", "/actuator/info"),
                pathMatchers(POST, "/api/auth/register", "/api/auth/login", "/api/auth/refresh", "/api/auth/logout",
                        "/api/auth/invitations/accept", "/api/auth/password-reset/request",
                        "/api/auth/password-reset/validate", "/api/auth/password-reset/confirm"));
        var bearer = new ServerBearerTokenAuthenticationConverter();
        var authorities = new JwtGrantedAuthoritiesConverter();
        authorities.setAuthoritiesClaimName("roles");
        authorities.setAuthorityPrefix("ROLE_");
        var converter = new JwtAuthenticationConverter();
        converter.setJwtGrantedAuthoritiesConverter(authorities);

        return http
                .csrf(ServerHttpSecurity.CsrfSpec::disable)
                .logout(ServerHttpSecurity.LogoutSpec::disable)
                .securityContextRepository(NoOpServerSecurityContextRepository.getInstance())
                .requestCache(cache -> cache.requestCache(NoOpServerRequestCache.getInstance()))
                .cors(cors -> cors.configurationSource(corsSource(allowedOrigins)))
                .exceptionHandling(errors -> errors
                        .authenticationEntryPoint((exchange, error) -> problem(exchange, json, HttpStatus.UNAUTHORIZED))
                        .accessDeniedHandler((exchange, error) -> problem(exchange, json, HttpStatus.FORBIDDEN)))
                .authorizeExchange(routes -> routes.matchers(publicRoutes).permitAll()
                        .pathMatchers(GET, "/api/users/me").authenticated()
                        .pathMatchers(PUT, "/api/users/me").authenticated()
                        .pathMatchers(POST, "/api/users/me/password").authenticated()
                        .pathMatchers(GET, "/api/users", "/api/users/{id}", "/api/users/invitations").hasRole("ADMIN")
                        .pathMatchers(POST, "/api/users/invitations", "/api/users/invitations/{id}/reissue",
                                "/api/users/{id}/sessions/revoke").hasRole("ADMIN")
                        .pathMatchers(PUT, "/api/users/{id}", "/api/users/{id}/roles", "/api/users/{id}/department").hasRole("ADMIN")
                        .pathMatchers(DELETE, "/api/users/{id}", "/api/users/invitations/{id}").hasRole("ADMIN")
                        .pathMatchers(GET, "/api/reports/nearby").denyAll()
                        .pathMatchers(POST, "/api/reports").hasRole("CITIZEN")
                        .pathMatchers(GET, "/api/reports/my").hasRole("CITIZEN")
                        .pathMatchers(GET, "/api/reports", "/api/reports/map").hasAnyRole("AGENT", "MANAGER", "ADMIN")
                        .pathMatchers(GET, "/api/reports/ai-processing-policy", "/api/reports/{id}", "/api/categories").authenticated()
                        .pathMatchers(GET, "/api/categories/admin").hasRole("ADMIN")
                        .pathMatchers(POST, "/api/categories", "/api/categories/import").hasRole("ADMIN")
                        .pathMatchers(PUT, "/api/categories/{id}").hasRole("ADMIN")
                        .pathMatchers(GET, "/api/workflow/pending-validation", "/api/stats/dashboard", "/api/departments").hasAnyRole("MANAGER", "ADMIN")
                        .pathMatchers(GET, "/api/departments/my").hasAnyRole("AGENT", "MANAGER", "ADMIN")
                        .pathMatchers(GET, "/api/workflow/cases").hasAnyRole("MANAGER", "ADMIN", "AGENT")
                        .pathMatchers(GET, "/api/workflow/cases/{id}/duplicates").hasAnyRole("MANAGER", "ADMIN")
                        .pathMatchers(GET, "/api/workflow/cases/{id}/external-ai-approval").hasAnyRole("MANAGER", "ADMIN")
                        .pathMatchers(POST, "/api/workflow/cases/{id}/external-ai-approval", "/api/workflow/cases/{id}/external-ai-reassessment").hasAnyRole("MANAGER", "ADMIN")
                        .pathMatchers(PUT, "/api/workflow/cases/{id}/validate").hasAnyRole("MANAGER", "ADMIN")
                        .pathMatchers(POST, "/api/workflow/cases/{id}/manual-review").hasAnyRole("MANAGER", "ADMIN")
                        .pathMatchers(POST, "/api/workflow/cases/{id}/assign", "/api/workflow/duplicates/{id}/merge", "/api/workflow/duplicates/{id}/dismiss").hasAnyRole("MANAGER", "ADMIN")
                        .pathMatchers(GET, "/api/workflow/my-assignments").hasRole("AGENT")
                        .pathMatchers(PUT, "/api/workflow/cases/{id}/status").hasAnyRole("AGENT", "MANAGER", "ADMIN")
                        .pathMatchers(POST, "/api/workflow/cases/{id}/comments").hasAnyRole("AGENT", "MANAGER", "ADMIN")
                        .pathMatchers(GET, "/api/workflow/cases/{id}/comments").hasAnyRole("AGENT", "MANAGER", "ADMIN")
                        .pathMatchers(POST, "/api/departments").hasRole("ADMIN")
                        .pathMatchers(PUT, "/api/departments/{id}").hasRole("ADMIN")
                        .pathMatchers(GET, "/api/departments/{id}/eligible-agents").hasAnyRole("MANAGER", "ADMIN")
                        .pathMatchers(GET, "/api/priority-rules").hasRole("ADMIN")
                        .pathMatchers(PUT, "/api/priority-rules").hasRole("ADMIN")
                        .pathMatchers(GET, "/api/notifications", "/api/notifications/stream", "/api/notifications/preferences").authenticated()
                        .pathMatchers(PUT, "/api/notifications/{id}/read", "/api/notifications/preferences").authenticated()
                        .pathMatchers(POST, "/api/ai/cost-estimate").hasAnyRole("MANAGER", "ADMIN")
                        .anyExchange().denyAll())
                .oauth2ResourceServer(resource -> resource
                        .bearerTokenConverter(exchange -> publicRoutes.matches(exchange)
                                .flatMap(match -> match.isMatch() ? Mono.empty() : bearer.convert(exchange)))
                        .authenticationEntryPoint((exchange, error) -> problem(exchange, json, HttpStatus.UNAUTHORIZED))
                        .jwt(jwt -> jwt.jwtAuthenticationConverter(new ReactiveJwtAuthenticationConverterAdapter(converter))))
                .build();
    }

    private UrlBasedCorsConfigurationSource corsSource(String allowedOrigins) {
        var cors = new CorsConfiguration();
        cors.setAllowedOrigins(Arrays.stream(allowedOrigins.split(",")).map(String::strip).filter(s -> !s.isEmpty()).toList());
        cors.setAllowedMethods(List.of("GET", "POST", "PUT", "DELETE", "OPTIONS"));
        cors.setAllowedHeaders(List.of("Authorization", "Content-Type", "Last-Event-ID"));
        cors.setExposedHeaders(List.of("Location", "Retry-After", "WWW-Authenticate"));
        cors.setAllowCredentials(true);
        cors.validateAllowCredentials();
        cors.setMaxAge(600L);
        var source = new UrlBasedCorsConfigurationSource();
        source.registerCorsConfiguration("/api/**", cors);
        return source;
    }

    private Mono<Void> problem(ServerWebExchange exchange, JsonMapper json, HttpStatus status) {
        boolean unauthenticated = status == HttpStatus.UNAUTHORIZED;
        var response = exchange.getResponse();
        response.setStatusCode(status);
        response.getHeaders().setContentType(MediaType.APPLICATION_PROBLEM_JSON);
        response.getHeaders().setCacheControl("no-store");
        if (unauthenticated) {
            response.getHeaders().set(HttpHeaders.WWW_AUTHENTICATE, "Bearer");
        }
        return response.writeWith(Mono.fromSupplier(() -> response.bufferFactory().wrap(json.writeValueAsBytes(Map.of(
                "type", "urn:civicsignal:problem:" + (unauthenticated ? "unauthenticated" : "forbidden"),
                "title", status.getReasonPhrase(), "status", status.value(),
                "detail", unauthenticated ? "A valid access token is required" : "Access is forbidden",
                "instance", exchange.getRequest().getPath().value(), "code", unauthenticated ? "UNAUTHENTICATED" : "FORBIDDEN",
                "traceId", UUID.randomUUID().toString())))));
    }
}
