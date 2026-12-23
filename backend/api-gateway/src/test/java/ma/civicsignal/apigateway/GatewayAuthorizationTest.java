package ma.civicsignal.apigateway;

import static org.assertj.core.api.Assertions.assertThat;

import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import com.sun.net.httpserver.HttpServer;
import java.io.ByteArrayInputStream;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.util.Date;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;

class GatewayAuthorizationTest {
    private static final String ISSUER = "https://auth.example.test";
    private static final String AUDIENCE = "civicsignal-test-api";
    private static final String ORIGIN = "https://portal.example.test";

    @Test
    void verifiesJwtPolicyCorsAndPublicCookieRoutesOverHttp() throws Exception {
        RSAKey trusted = new RSAKeyGenerator(2048).keyIDFromThumbprint(true).generate();
        RSAKey attacker = new RSAKeyGenerator(2048).generate();
        HttpServer upstream = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        var forwarded = new AtomicInteger();
        var uploadBytes = new AtomicInteger();

        upstream.createContext("/jwks", exchange -> {
            byte[] keys = new JWKSet(trusted.toPublicJWK()).toString().getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, keys.length);
            try (var output = exchange.getResponseBody()) {
                output.write(keys);
            }
        });

        upstream.createContext("/", exchange -> {
            forwarded.incrementAndGet();
            if (exchange.getRequestMethod().equals("POST") && exchange.getRequestURI().getPath().equals("/api/reports")) {
                try (var body = exchange.getRequestBody()) {
                    uploadBytes.set(body.readAllBytes().length);
                }
            }
            boolean identityStripped = exchange.getRequestHeaders().getFirst("X-User-Id") == null
                    && exchange.getRequestHeaders().getFirst("X-User-Roles") == null;
            exchange.sendResponseHeaders(identityStripped ? 204 : 500, -1);
            exchange.close();
        });

        upstream.start();

        String backend = "http://127.0.0.1:" + upstream.getAddress().getPort();

        try (var http = HttpClient.newHttpClient(); var application = new SpringApplicationBuilder(ApiGatewayApplication.class).run(
                "--server.port=0", "--eureka.client.enabled=false",
                "--AUTH_JWKS_URI=" + backend + "/jwks", "--AUTH_JWT_ISSUER=" + ISSUER,
                "--AUTH_JWT_AUDIENCE=" + AUDIENCE, "--AUTH_ALLOWED_ORIGINS=" + ORIGIN,
                "--spring.cloud.gateway.server.webflux.routes[0].id=test-upstream",
                "--spring.cloud.gateway.server.webflux.routes[0].uri=" + backend,
                "--spring.cloud.gateway.server.webflux.routes[0].predicates[0]=Path=/api/**")) {

            int port = ((WebServerApplicationContext) application).getWebServer().getPort();
            String gateway = "http://127.0.0.1:" + port;
            Instant deadline = Instant.now().plusSeconds(600);

            String citizen = token(trusted, trusted.getKeyID(), JWSAlgorithm.RS256, ISSUER, AUDIENCE, deadline, "CITIZEN");
            String manager = token(trusted, trusted.getKeyID(), JWSAlgorithm.RS256, ISSUER, AUDIENCE, deadline, "MANAGER");
            String admin = token(trusted, trusted.getKeyID(), JWSAlgorithm.RS256, ISSUER, AUDIENCE, deadline, "ADMIN");
            String agent = token(trusted, trusted.getKeyID(), JWSAlgorithm.RS256, ISSUER, AUDIENCE, deadline, "AGENT");
            String expired = token(trusted, trusted.getKeyID(), JWSAlgorithm.RS256, ISSUER, AUDIENCE,
                    Instant.now().minusSeconds(120), "CITIZEN");

            assertDenied(send(http, request(gateway, "/api/reports/my", null)), 401);

            for (String invalid : List.of(
                    token(attacker, trusted.getKeyID(), JWSAlgorithm.RS256, ISSUER, AUDIENCE, deadline, "CITIZEN"),
                    expired,
                    token(trusted, "unknown-key", JWSAlgorithm.RS256, ISSUER, AUDIENCE, deadline, "CITIZEN"),
                    token(trusted, null, JWSAlgorithm.RS256, ISSUER, AUDIENCE, deadline, "CITIZEN"),
                    token(trusted, trusted.getKeyID(), JWSAlgorithm.RS512, ISSUER, AUDIENCE, deadline, "CITIZEN"),
                    token(trusted, trusted.getKeyID(), JWSAlgorithm.RS256, "https://other.example.test", AUDIENCE, deadline, "CITIZEN"),
                    token(trusted, trusted.getKeyID(), JWSAlgorithm.RS256, ISSUER, "other-audience", deadline, "CITIZEN"),
                    token(trusted, trusted.getKeyID(), JWSAlgorithm.RS256, ISSUER, AUDIENCE, null, "CITIZEN"))) {
                assertDenied(send(http, request(gateway, "/api/reports/my", invalid)), 401);
            }

            assertDenied(send(http, request(gateway, "/api/reports", citizen)), 403);
            assertDenied(send(http, request(gateway, "/api/users", citizen)
                    .header("X-User-Roles", "ADMIN")), 403);
            assertDenied(send(http, request(gateway, "/api/reports/nearby", admin)), 403);
            assertDenied(send(http, request(gateway, "/api/auth/.well-known/jwks.json", admin)), 403);
            assertDenied(send(http, request(gateway, "/api/ai/health", admin)), 403);
            assertDenied(send(http, request(gateway, "/api/workflow/my-assignments", manager)), 403);
            assertDenied(send(http, request(gateway, "/api/workflow/cases", citizen)), 403);
            assertDenied(send(http, request(gateway, "/api/stats/dashboard", agent)), 403);
            assertThat(forwarded).hasValue(0);

            assertThat(send(http, request(gateway, "/api/reports/my", citizen)
                    .header("X-User-Id", "forged").header("X-User-Roles", "ADMIN")).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, "/api/workflow/my-assignments", agent)).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, "/api/stats/dashboard", manager)).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, "/api/users", admin)).statusCode()).isEqualTo(204);

            assertCors(http, gateway);

            assertThat(send(http, request(gateway, "/api/auth/refresh", expired)
                    .POST(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, "/api/workflow/cases", agent)).statusCode()).isEqualTo(204);
            assertThat(forwarded).hasValue(6);

            assertReportUploadLimit(http, gateway, citizen);
            assertThat(forwarded).hasValue(7);
            assertThat(uploadBytes).hasValue(3);

            String manualReview = "/api/workflow/cases/00000000-0000-4000-8000-000000000001/manual-review";

            assertDenied(send(http, request(gateway, manualReview, citizen)
                    .POST(HttpRequest.BodyPublishers.noBody())), 403);
            assertDenied(send(http, request(gateway, manualReview, agent)
                    .POST(HttpRequest.BodyPublishers.noBody())), 403);
            assertThat(send(http, request(gateway, manualReview, manager)
                    .POST(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, manualReview, admin)
                    .POST(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);
            assertThat(forwarded).hasValue(9);

            String comments = "/api/workflow/cases/00000000-0000-4000-8000-000000000001/comments";
            assertDenied(send(http, request(gateway, comments, citizen)), 403);

            for (String staff : List.of(agent, manager, admin)) {
                assertThat(send(http, request(gateway, comments, staff)).statusCode()).isEqualTo(204);
            }

            assertThat(forwarded).hasValue(12);

            String invitations = "/api/users/invitations";
            String acceptance = "/api/auth/invitations/accept";
            assertDenied(send(http, request(gateway, invitations, manager)), 403);
            assertDenied(send(http, request(gateway, invitations, null)
                    .POST(HttpRequest.BodyPublishers.noBody())), 401);
            assertThat(send(http, request(gateway, invitations, admin)
                    .POST(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, acceptance, expired)
                    .POST(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);
            assertThat(forwarded).hasValue(14);

            String department = "/api/departments/00000000-0000-4000-8000-000000000001";
            assertDenied(send(http, request(gateway, department, manager)
                    .PUT(HttpRequest.BodyPublishers.noBody())), 403);
            assertDenied(send(http, request(gateway, department + "/eligible-agents", agent)), 403);
            assertDenied(send(http, request(gateway, "/api/internal/auth/eligibility/00000000-0000-4000-8000-000000000001",
                    admin)), 403);
            assertThat(send(http, request(gateway, department, admin)
                    .PUT(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, department + "/eligible-agents", manager)).statusCode()).isEqualTo(204);
            assertThat(forwarded).hasValue(16);

            for (String nonAdmin : List.of(citizen, agent, manager)) {
                assertDenied(send(http, request(gateway, "/api/categories/admin", nonAdmin)), 403);
                assertDenied(send(http, request(gateway, "/api/categories/import", nonAdmin)
                        .POST(HttpRequest.BodyPublishers.noBody())), 403);
            }

            assertThat(send(http, request(gateway, "/api/categories", citizen)).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, "/api/categories/admin", admin)).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, "/api/categories/import", admin)
                    .POST(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);

            String caseDuplicates = "/api/workflow/cases/00000000-0000-4000-8000-000000000001/duplicates";
            assertDenied(send(http, request(gateway, caseDuplicates, citizen)), 403);
            assertDenied(send(http, request(gateway, caseDuplicates, agent)), 403);
            assertThat(send(http, request(gateway, caseDuplicates, manager)).statusCode()).isEqualTo(204);

            String externalApproval = "/api/workflow/cases/00000000-0000-4000-8000-000000000001/external-ai-approval";
            String externalReassess = "/api/workflow/cases/00000000-0000-4000-8000-000000000001/external-ai-reassessment";
            assertDenied(send(http, request(gateway, externalApproval, citizen)), 403);
            assertDenied(send(http, request(gateway, externalApproval, agent)), 403);
            assertDenied(send(http, request(gateway, externalApproval, citizen).POST(HttpRequest.BodyPublishers.noBody())), 403);
            assertDenied(send(http, request(gateway, externalReassess, agent).POST(HttpRequest.BodyPublishers.noBody())), 403);
            assertDenied(send(http, request(gateway, "/api/internal/workflow/external-ai-requests/pending", admin)), 403);
            assertThat(send(http, request(gateway, externalApproval, manager)).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, externalApproval, admin).POST(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, externalReassess, manager).POST(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);

            assertDenied(send(http, request(gateway, "/api/reports/ai-processing-policy", null)), 401);
            assertThat(send(http, request(gateway, "/api/reports/ai-processing-policy", citizen)).statusCode()).isEqualTo(204);

            // Account management & public password recovery routes
            assertDenied(send(http, request(gateway, "/api/users/me", null).PUT(HttpRequest.BodyPublishers.noBody())), 401);
            assertDenied(send(http, request(gateway, "/api/users/me/password", null).POST(HttpRequest.BodyPublishers.noBody())), 401);
            assertThat(send(http, request(gateway, "/api/users/me", citizen).PUT(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, "/api/users/me/password", manager).POST(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, "/api/auth/password-reset/request", null).POST(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, "/api/auth/password-reset/validate", expired).POST(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, "/api/auth/password-reset/confirm", null).POST(HttpRequest.BodyPublishers.noBody())).statusCode()).isEqualTo(204);

            assertDenied(send(http, request(gateway, "/api/departments/my", citizen)), 403);
            assertThat(send(http, request(gateway, "/api/departments/my", agent)).statusCode()).isEqualTo(204);
            assertThat(send(http, request(gateway, "/api/departments/my", manager)).statusCode()).isEqualTo(204);

            assertThat(forwarded).hasValue(31);
        } finally {
            upstream.stop(0);
        }
    }

    private void assertReportUploadLimit(HttpClient http, String gateway, String citizen) throws Exception {
        byte[] oversized = new byte[26 * 1024 * 1024 + 1];

        for (var publisher : List.of(HttpRequest.BodyPublishers.ofByteArray(oversized),
                HttpRequest.BodyPublishers.ofInputStream(() -> new ByteArrayInputStream(oversized)))) {

            var result = send(http, request(gateway, "/api/reports", citizen)
                    .header("Content-Type", "multipart/form-data; boundary=test").POST(publisher));

            assertThat(result.statusCode()).isEqualTo(413);
            assertThat(result.headers().firstValue("Content-Type")).contains("application/problem+json");
            assertThat(result.body()).contains("PAYLOAD_TOO_LARGE");
        }

        var streamed = send(http, request(gateway, "/api/reports", citizen)
                .header("Content-Type", "multipart/form-data; boundary=test")
                .POST(HttpRequest.BodyPublishers.ofInputStream(() -> new ByteArrayInputStream(new byte[]{1, 2, 3}))));

        assertThat(streamed.statusCode()).isEqualTo(204);
    }

    private void assertCors(HttpClient http, String gateway) throws Exception {
        var allowed = send(http, request(gateway, "/api/notifications/stream", null)
                .method("OPTIONS", HttpRequest.BodyPublishers.noBody())
                .header("Origin", ORIGIN)
                .header("Access-Control-Request-Method", "GET")
                .header("Access-Control-Request-Headers", "authorization,last-event-id"));

        assertThat(allowed.statusCode()).isEqualTo(200);
        assertThat(allowed.headers().firstValue("Access-Control-Allow-Origin")).contains(ORIGIN);
        assertThat(allowed.headers().firstValue("Access-Control-Allow-Credentials")).contains("true");

        var denied = send(http, request(gateway, "/api/auth/login", null)
                .method("OPTIONS", HttpRequest.BodyPublishers.noBody())
                .header("Origin", "https://untrusted.example.test").header("Access-Control-Request-Method", "POST"));

        assertThat(denied.statusCode()).isEqualTo(403);
        assertThat(denied.headers().firstValue("Access-Control-Allow-Origin")).isEmpty();
    }

    private String token(RSAKey key, String kid, JWSAlgorithm algorithm, String issuer, String audience,
                         Instant expiry, String role) throws Exception {

        var builder = new JWTClaimsSet.Builder().issuer(issuer).audience(audience)
                .subject(UUID.randomUUID().toString()).jwtID(UUID.randomUUID().toString())
                .issueTime(Date.from(Instant.now().minusSeconds(300))).claim("roles", List.of(role));

        if (expiry != null) {
            builder.expirationTime(Date.from(expiry));
        }

        var jwt = new SignedJWT(new JWSHeader.Builder(algorithm).keyID(kid).build(), builder.build());
        jwt.sign(new RSASSASigner(key));
        return jwt.serialize();
    }

    private HttpRequest.Builder request(String gateway, String path, String token) {
        var request = HttpRequest.newBuilder(URI.create(gateway + path)).timeout(Duration.ofSeconds(10));

        if (token != null) {
            request.header("Authorization", "Bearer " + token);
        }

        return request;
    }

    private HttpResponse<String> send(HttpClient http, HttpRequest.Builder request) throws Exception {
        return http.send(request.build(), HttpResponse.BodyHandlers.ofString());
    }

    private void assertDenied(HttpResponse<String> response, int status) {
        assertThat(response.statusCode()).isEqualTo(status);

        assertThat(response.headers().firstValue("Content-Type")).hasValueSatisfying(value ->
                assertThat(value).startsWith("application/problem+json"));

        assertThat(response.body()).contains(status == 401 ? "UNAUTHENTICATED" : "FORBIDDEN");

        if (status == 401) {
            assertThat(response.headers().firstValue("WWW-Authenticate")).contains("Bearer");
        }
    }
}
