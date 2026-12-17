package ma.civicsignal.authservice.service;

import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import java.net.ProxySelector;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.util.Date;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.authservice.entity.RoleName;
import ma.civicsignal.authservice.exception.AuthFailure;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import tools.jackson.databind.json.JsonMapper;

@Component
public class WorkflowEligibilityClient {
    public record Eligibility(RoleName role, boolean enabled, UUID departmentId) {}
    public record Change(UUID staffId, Eligibility current, Eligibility requested) {}

    private final JsonMapper json;
    private final URI workflowOrigin;
    private final String keyFile;
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2))
            .proxy(ProxySelector.of(null)).followRedirects(HttpClient.Redirect.NEVER).build();

    public WorkflowEligibilityClient(JsonMapper json,
            @Value("${AUTH_WORKFLOW_URL:http://127.0.0.1:8083}") String workflowUrl,
            @Value("${AUTH_ELIGIBILITY_PRIVATE_JWK_FILE:}") String keyFile) {
        this.json = json;
        this.workflowOrigin = validateOrigin(workflowUrl);
        this.keyFile = keyFile;
    }

    private static URI validateOrigin(String value) {
        var invalid = new IllegalArgumentException("AUTH_WORKFLOW_URL must be an HTTPS origin or a loopback HTTP origin");
        URI origin;
        try {
            origin = URI.create(value);
        } catch (IllegalArgumentException failure) {
            throw invalid; // Configuration errors can contain credentials. Report only the setting name.
        }
        String host = origin.getHost();
        boolean http = "http".equalsIgnoreCase(origin.getScheme());
        boolean loopback = host != null && Set.of("localhost", "127.0.0.1", "[::1]").contains(host.toLowerCase(Locale.ROOT));
        if (host == null || origin.getRawUserInfo() != null || origin.getRawQuery() != null
                || origin.getRawFragment() != null || !Set.of("", "/").contains(origin.getRawPath())
                || origin.getPort() == 0 || origin.getPort() > 65535
                || !("https".equalsIgnoreCase(origin.getScheme()) || (http && loopback))) {
            throw invalid;
        }
        if (http && "localhost".equalsIgnoreCase(host)) {
            return URI.create("http://127.0.0.1" + (origin.getPort() == -1 ? "" : ":" + origin.getPort()));
        }
        return origin;
    }

    public boolean configured() {
        return !keyFile.isBlank();
    }

    public void reserve(UUID id, Change change) {
        var response = send(id, "", change);
        if (response.statusCode() != 409 && response.statusCode() != 200) throw unavailable();
        var body = parse(response);
        if (response.statusCode() == 409) {
            var reason = switch (body.path("code").asString()) {
                case "UNRESOLVED_ASSIGNMENTS" -> AuthFailure.Reason.UNRESOLVED_ASSIGNMENTS;
                case "DEPARTMENT_INACTIVE" -> AuthFailure.Reason.DEPARTMENT_INACTIVE;
                case "ELIGIBILITY_CHANGE_PENDING", "OPERATION_CONFLICT" -> AuthFailure.Reason.ELIGIBILITY_CONFLICT;
                default -> AuthFailure.Reason.WORKFLOW_SAFEGUARD_UNAVAILABLE;
            };
            throw new AuthFailure(reason);
        }
        if (response.statusCode() != 200 || !"RESERVED".equals(body.path("state").asString())) throw unavailable();
    }

    public void complete(UUID id, Change change, String outcome) {
        var response = send(id, "/outcome", Map.of("change", change, "outcome", outcome));
        if (response.statusCode() != 200
                || !outcome.equals(parse(response).path("state").asString())) throw unavailable();
    }

    private tools.jackson.databind.JsonNode parse(HttpResponse<String> response) {
        try {
            return json.readTree(response.body());
        } catch (tools.jackson.core.JacksonException failure) {
            throw unavailable();
        }
    }

    private HttpResponse<String> send(UUID id, String suffix, Object body) {
        try {
            var request = HttpRequest.newBuilder(workflowOrigin.resolve("/internal/auth/eligibility/" + id + suffix))
                    .header("Authorization", "Bearer " + token()).header("Content-Type", "application/json")
                    .timeout(Duration.ofSeconds(5))
                    .PUT(HttpRequest.BodyPublishers.ofString(json.writeValueAsString(body))).build();
            return http.send(request, HttpResponse.BodyHandlers.ofString());
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw unavailable();
        } catch (Exception failure) {
            throw unavailable();
        }
    }

    private String token() throws Exception {
        var key = RSAKey.parse(Files.readString(Path.of(keyFile)));
        if (!key.isPrivate() || key.size() < 2048 || key.getKeyID() == null || key.getKeyID().isBlank()) throw unavailable();
        Instant now = Instant.now();
        var claims = new JWTClaimsSet.Builder().issuer("https://civicsignal.internal/auth").subject("auth-service")
                .audience("civicsignal-workflow-eligibility").claim("scope", "staff-eligibility:write")
                .issueTime(Date.from(now)).expirationTime(Date.from(now.plusSeconds(60)))
                .jwtID(UUID.randomUUID().toString()).build();
        var token = new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.getKeyID()).build(), claims);
        token.sign(new RSASSASigner(key));
        return token.serialize();
    }

    private static AuthFailure unavailable() {
        return new AuthFailure(AuthFailure.Reason.WORKFLOW_SAFEGUARD_UNAVAILABLE);
    }
}
