package ma.civicsignal.reportservice.service;

import static ma.civicsignal.reportservice.exception.ReportFailure.Reason.*;

import java.net.URI;
import java.net.http.HttpClient;
import java.time.Duration;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.reportservice.entity.Report;
import ma.civicsignal.reportservice.exception.ReportFailure;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import tools.jackson.databind.JsonNode;

@Component
public class WorkflowReportAccess {
    private static final Set<String> STAFF_ROLES = Set.of("ROLE_ADMIN", "ROLE_MANAGER", "ROLE_AGENT");
    private static final Set<String> LOOPBACK = Set.of("localhost", "127.0.0.1", "[::1]");

    private final URI cases;
    private final URI mapScope;
    private final RestClient workflow;

    public WorkflowReportAccess(@Value("${REPORT_WORKFLOW_URL:http://127.0.0.1:8083}") URI origin) {
        String host = origin.getHost();
        String scheme = origin.getScheme();
        boolean localHttp = "http".equalsIgnoreCase(scheme) && host != null
                && LOOPBACK.contains(host.toLowerCase(Locale.ROOT));
        if (host == null || origin.getRawUserInfo() != null || origin.getRawQuery() != null
                || origin.getRawFragment() != null || !Set.of("", "/").contains(origin.getRawPath())
                || (!"https".equalsIgnoreCase(scheme) && !localHttp)) {
            throw new IllegalArgumentException("REPORT_WORKFLOW_URL must be an HTTPS origin or local loopback HTTP origin");
        }
        cases = origin.resolve("/workflow/cases");
        mapScope = origin.resolve("/internal/workflow/report-map-scope");
        var http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2))
                .followRedirects(HttpClient.Redirect.NEVER).build();
        var requests = new JdkClientHttpRequestFactory(http);
        requests.setReadTimeout(Duration.ofSeconds(5));
        workflow = RestClient.builder().requestFactory(requests).build();
    }

    Map<UUID, MapGrant> authorizeMap(JwtAuthenticationToken caller, List<UUID> reportIds, UUID departmentId) {
        if (!isStaff(caller)) throw new ReportFailure(FORBIDDEN);
        try {
            return workflow.post().uri(mapScope).headers(headers -> {
                        headers.setBearerAuth(caller.getToken().getTokenValue());
                        headers.setCacheControl("no-cache, no-store");
                    }).contentType(MediaType.APPLICATION_JSON).accept(MediaType.APPLICATION_JSON)
                    .body(new MapScopeRequest(reportIds, departmentId)).exchange((request, response) -> {
                        int status = response.getStatusCode().value();
                        if (status == 401 || status == 403) throw new ReportFailure(FORBIDDEN);
                        if (status != 200) throw new ReportFailure(WORKFLOW_UNAVAILABLE);
                        var rows = response.bodyTo(new ParameterizedTypeReference<List<MapGrant>>() {});
                        if (rows == null || rows.size() > reportIds.size()) throw new ReportFailure(WORKFLOW_UNAVAILABLE);
                        var requested = Set.copyOf(reportIds);
                        Map<UUID, MapGrant> grants = new HashMap<>();
                        for (var row : rows) {
                            if (row == null || row.reportId() == null || row.status() == null || !requested.contains(row.reportId())
                                    || grants.putIfAbsent(row.reportId(), row) != null) {
                                throw new ReportFailure(WORKFLOW_UNAVAILABLE);
                            }
                        }
                        return grants;
                    });
        } catch (RestClientException | IllegalArgumentException failure) {
            throw new ReportFailure(WORKFLOW_UNAVAILABLE);
        }
    }

    private record MapScopeRequest(List<UUID> reportIds, UUID departmentId) {}
    record MapGrant(UUID reportId, Report.Status status, String categoryCode, Report.Priority priority) {}

    static boolean isStaff(JwtAuthenticationToken caller) {
        return caller != null && caller.isAuthenticated()
                && caller.getAuthorities().stream().anyMatch(role -> STAFF_ROLES.contains(role.getAuthority()));
    }

    Grant authorize(JwtAuthenticationToken caller, UUID reportId) {
        if (!isStaff(caller)) {
            throw new ReportFailure(FORBIDDEN);
        }
        try {
            return workflow.get().uri(URI.create(cases + "?reportId=" + reportId))
                    .headers(headers -> {
                        headers.setBearerAuth(caller.getToken().getTokenValue());
                        headers.setCacheControl("no-cache, no-store");
                    })
                    .accept(MediaType.APPLICATION_JSON)
                    .exchange((request, response) -> {
                        switch (response.getStatusCode().value()) {
                            case 401, 403 -> throw new ReportFailure(FORBIDDEN);
                            case 404 -> throw new ReportFailure(REPORT_NOT_FOUND);
                            case 200 -> {
                                var decision = response.bodyTo(JsonNode.class);
                                if (decision == null || !reportId.toString().equals(decision.path("reportId").asText())
                                        || !decision.path("id").isTextual()
                                        || decision.path("id").asText().length() != 36) {
                                    throw new ReportFailure(WORKFLOW_UNAVAILABLE);
                                }
                                UUID.fromString(decision.path("id").asText());
                                return new Grant(reportId);
                            }
                            default -> throw new ReportFailure(WORKFLOW_UNAVAILABLE);
                        }
                    });
        } catch (RestClientException | IllegalArgumentException failure) {
            throw new ReportFailure(WORKFLOW_UNAVAILABLE);
        }
    }

    /** A request-local decision from Workflow. Never cache it or expose it to clients. */
    public static final class Grant {
        private final UUID reportId;

        private Grant(UUID reportId) {
            this.reportId = reportId;
        }

        public UUID reportId() {
            return reportId;
        }
    }
}
