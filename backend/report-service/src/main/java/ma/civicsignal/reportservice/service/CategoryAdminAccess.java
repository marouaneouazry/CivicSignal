package ma.civicsignal.reportservice.service;

import static ma.civicsignal.reportservice.exception.ReportFailure.Reason.AUTH_UNAVAILABLE;
import static ma.civicsignal.reportservice.exception.ReportFailure.Reason.FORBIDDEN;

import java.net.URI;
import java.net.http.HttpClient;
import java.time.Duration;
import java.util.Locale;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.reportservice.exception.ReportFailure;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import tools.jackson.databind.JsonNode;

@Component
public class CategoryAdminAccess {
    private final RestClient auth;
    private final URI currentUser;

    public CategoryAdminAccess(@Value("${REPORT_AUTH_URL:http://127.0.0.1:8081}") URI origin) {
        String host = origin.getHost();
        boolean localHttp = "http".equalsIgnoreCase(origin.getScheme()) && host != null
                && Set.of("localhost", "127.0.0.1", "[::1]").contains(host.toLowerCase(Locale.ROOT));
        if (host == null || origin.getRawUserInfo() != null || origin.getRawQuery() != null
                || origin.getRawFragment() != null || !Set.of("", "/").contains(origin.getRawPath())
                || (!"https".equalsIgnoreCase(origin.getScheme()) && !localHttp)) {
            throw new IllegalArgumentException("REPORT_AUTH_URL must be an HTTPS origin or a loopback HTTP origin");
        }
        currentUser = origin.resolve("/users/me");
        var client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2))
                .followRedirects(HttpClient.Redirect.NEVER).build();
        var requests = new JdkClientHttpRequestFactory(client);
        requests.setReadTimeout(Duration.ofSeconds(5));
        auth = RestClient.builder().requestFactory(requests).build();
    }

    public UUID requireAdmin(JwtAuthenticationToken caller) {
        if (caller == null || !caller.isAuthenticated()
                || caller.getAuthorities().stream().noneMatch(role -> role.getAuthority().equals("ROLE_ADMIN"))) {
            throw new ReportFailure(FORBIDDEN);
        }
        UUID actor = UUID.fromString(caller.getToken().getSubject());
        try {
            return auth.get().uri(currentUser).accept(MediaType.APPLICATION_JSON)
                    .headers(headers -> {
                        headers.setBearerAuth(caller.getToken().getTokenValue());
                        headers.setCacheControl("no-cache, no-store");
                    }).exchange((request, response) -> {
                        int status = response.getStatusCode().value();
                        if (status == 401 || status == 403 || status == 404) {
                            throw new ReportFailure(FORBIDDEN);
                        }
                        if (status != 200) {
                            throw new ReportFailure(AUTH_UNAVAILABLE);
                        }
                        var user = response.bodyTo(JsonNode.class);
                        if (user == null || !actor.toString().equals(user.path("id").asText())
                                || !user.path("enabled").isBoolean() || !user.path("roles").isArray()) {
                            throw new ReportFailure(AUTH_UNAVAILABLE);
                        }
                        for (var role : user.path("roles")) {
                            if (user.path("enabled").asBoolean() && "ADMIN".equals(role.asText())) {
                                return actor;
                            }
                        }
                        throw new ReportFailure(FORBIDDEN);
                    });
        } catch (RestClientException | IllegalArgumentException failure) {
            throw new ReportFailure(AUTH_UNAVAILABLE);
        }
    }
}
