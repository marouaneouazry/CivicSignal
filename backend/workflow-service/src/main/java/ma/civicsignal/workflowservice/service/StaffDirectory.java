package ma.civicsignal.workflowservice.service;

import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.util.Date;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.workflowservice.dto.WorkflowDtos.EligibleAgent;
import ma.civicsignal.workflowservice.dto.WorkflowDtos.Page;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import tools.jackson.databind.json.JsonMapper;

@Component
public class StaffDirectory {
    private final String authUrl, reportUrl, privateKey;
    private final JsonMapper json;
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build();
    public record Staff(UUID id, boolean enabled, Set<String> roles, UUID departmentId) {}
    public StaffDirectory(JsonMapper json,
                          @Value("${WORKFLOW_AUTH_URL:http://127.0.0.1:8081}") String authUrl,
                          @Value("${WORKFLOW_REPORT_URL:http://127.0.0.1:8082}") String reportUrl,
                          @Value("${WORKFLOW_DIRECTORY_PRIVATE_JWK_FILE:}") String privateKey) {
        this.json = json; this.authUrl = authUrl; this.reportUrl = reportUrl; this.privateKey = privateKey;
    }

    /** Fail closed; no account or membership inferred from a caller-supplied UUID. */
    public Staff lookup(UUID id) {
        try {
            var response = get(authUrl + "/internal/workflow/staff/" + id, token());
            if (response.statusCode() == 404) return null;
            if (response.statusCode() != 200) throw WorkflowProblem.unavailable();
            var staff = json.readValue(response.body(), Staff.class);
            if (!id.equals(staff.id()) || staff.roles() == null) throw WorkflowProblem.unavailable();
            return staff;
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt(); throw WorkflowProblem.unavailable();
        } catch (Exception exception) { throw WorkflowProblem.unavailable(); }
    }

    public Page<EligibleAgent> eligibleAgents(UUID id, int page, int size, List<UUID> excluded) {
        try {
            var request = HttpRequest.newBuilder(URI.create(authUrl + "/internal/workflow/staff/eligible-agents"))
                    .header("Authorization", "Bearer " + token()).header("Content-Type", "application/json")
                    .timeout(Duration.ofSeconds(5)).POST(HttpRequest.BodyPublishers.ofString(json.writeValueAsString(
                            Map.of("departmentId", id, "page", page, "size", size, "excluded", excluded)))).build();
            var response = http.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() != 200) throw WorkflowProblem.unavailable();
            return json.readValue(response.body(), new tools.jackson.core.type.TypeReference<Page<EligibleAgent>>() {});
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw WorkflowProblem.unavailable();
        } catch (Exception exception) {
            throw WorkflowProblem.unavailable();
        }
    }

    private String token() throws Exception {
        if (privateKey.isBlank()) throw WorkflowProblem.unavailable();
        var key = RSAKey.parse(Files.readString(Path.of(privateKey)));
        if (!key.isPrivate() || key.getKeyID() == null || key.getKeyID().isBlank() || key.size() < 2048) {
            throw WorkflowProblem.unavailable();
        }
        var now = Instant.now();
        var claims = new JWTClaimsSet.Builder().issuer("https://civicsignal.internal/workflow").subject("workflow-service")
                .audience("civicsignal-auth-directory").claim("scope", "staff:read")
                .issueTime(Date.from(now)).expirationTime(Date.from(now.plusSeconds(60)))
                .jwtID(UUID.randomUUID().toString()).build();
        var token = new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.getKeyID()).build(), claims);
        token.sign(new RSASSASigner(key));
        return token.serialize();
    }

    /** Report owns category activity; forward the already-verified user token to its approved endpoint. */
    public Set<String> activeCategories(String userToken) {
        try {
            var result = get(reportUrl + "/categories", userToken);
            if (result.statusCode() != 200) throw WorkflowProblem.unavailable();
            var root = json.readTree(result.body());
            if (!root.isArray()) throw WorkflowProblem.unavailable();
            var codes = new HashSet<String>();
            for (var category : root) {
                if (category.path("active").isBoolean() && category.path("active").asBoolean()
                        && category.path("code").isTextual()) codes.add(category.path("code").asText());
            }
            return Set.copyOf(codes);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt(); throw WorkflowProblem.unavailable();
        } catch (Exception exception) { throw WorkflowProblem.unavailable(); }
    }
    private HttpResponse<String> get(String url, String token) throws Exception {
        var request = HttpRequest.newBuilder(URI.create(url)).header("Authorization", "Bearer " + token)
                .timeout(Duration.ofSeconds(5)).GET().build();
        return http.send(request, HttpResponse.BodyHandlers.ofString());
    }
}
