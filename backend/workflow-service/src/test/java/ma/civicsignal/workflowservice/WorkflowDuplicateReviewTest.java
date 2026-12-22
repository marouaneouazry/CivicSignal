package ma.civicsignal.workflowservice;

import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.Trigger.*;
import static org.junit.jupiter.api.Assertions.*;

import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.Date;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Executors;
import ma.civicsignal.workflowservice.service.WorkflowDuplicateService;
import ma.civicsignal.workflowservice.service.WorkflowLifecycle;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Testcontainers
class WorkflowDuplicateReviewTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final Map<UUID, Map<String, Object>> STAFF = new ConcurrentHashMap<>();

    @Container
    static final PostgreSQLContainer POSTGRES = new PostgreSQLContainer("postgres:17.12")
            .withDatabaseName("workflow_db")
            .withUsername("workflow_test")
            .withPassword(UUID.randomUUID().toString());

    @Test
    void persistsDeduplicatesAuthorizesAuditsPreventsCyclesAndHandlesConcurrentReviews(@TempDir Path keys) throws Exception {
        var userKey = new RSAKeyGenerator(2048).keyID("dup-user").generate();
        var workload = new RSAKeyGenerator(2048).keyID("dup-wf").generate();
        Path keyFile = Files.writeString(keys.resolve("wf-priv.json"), workload.toJSONString());

        var upstream = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        upstream.createContext("/jwks", ex -> reply(ex, 200, new JWKSet(userKey.toPublicJWK()).toString()));
        upstream.createContext("/internal/workflow/staff/", ex -> {
            UUID sid = UUID.fromString(ex.getRequestURI().getPath().substring("/internal/workflow/staff/".length()));
            var rec = STAFF.get(sid);
            reply(ex, rec == null ? 404 : 200, rec == null ? "{}" : JSON.writeValueAsString(rec));
        });
        upstream.start();
        String url = "http://127.0.0.1:" + upstream.getAddress().getPort();

        try (var app = new SpringApplicationBuilder(WorkflowServiceApplication.class).run(
                "--spring.datasource.url=" + POSTGRES.getJdbcUrl(),
                "--spring.datasource.username=" + POSTGRES.getUsername(),
                "--spring.datasource.password=" + POSTGRES.getPassword(),
                "--server.port=0",
                "--eureka.client.enabled=false",
                "--spring.cloud.discovery.enabled=false",
                "--civicsignal.messaging.enabled=false",
                "--AUTH_JWKS_URI=" + url + "/jwks",
                "--AUTH_JWT_ISSUER=https://auth.example.test",
                "--AUTH_JWT_AUDIENCE=dup-test",
                "--WORKFLOW_AUTH_URL=" + url,
                "--WORKFLOW_REPORT_URL=" + url,
                "--WORKFLOW_DIRECTORY_PRIVATE_JWK_FILE=" + keyFile);
             var http = HttpClient.newHttpClient()) {

            String base = "http://127.0.0.1:" + ((WebServerApplicationContext) app).getWebServer().getPort();
            var db = app.getBean(JdbcTemplate.class);
            var lifecycle = app.getBean(WorkflowLifecycle.class);
            var dupService = app.getBean(WorkflowDuplicateService.class);

            UUID adminId = UUID.randomUUID(), managerId = UUID.randomUUID(), agentId = UUID.randomUUID(), citizenId = UUID.randomUUID();
            STAFF.put(adminId, Map.of("id", adminId, "enabled", true, "roles", List.of("ADMIN")));
            String adminJwt = token(userKey, adminId, "ADMIN");
            var deptResp = send(http, base, adminJwt, "POST", "/departments", Map.of("name", "Voirie"));
            assertEquals(201, deptResp.statusCode());
            UUID deptId = UUID.fromString(JSON.readTree(deptResp.body()).path("id").asText());
            STAFF.put(managerId, Map.of("id", managerId, "enabled", true, "roles", List.of("MANAGER"), "departmentId", deptId));
            STAFF.put(agentId, Map.of("id", agentId, "enabled", true, "roles", List.of("AGENT"), "departmentId", deptId));
            String managerJwt = token(userKey, managerId, "MANAGER");
            String agentJwt = token(userKey, agentId, "AGENT");
            String citizenJwt = token(userKey, citizenId, "CITIZEN");

            UUID reportA = UUID.randomUUID(), reportB = UUID.randomUUID(), reportC = UUID.randomUUID(), reportD = UUID.randomUUID();
            for (UUID r : List.of(reportA, reportB, reportC, reportD)) {
                lifecycle.applyEvent(UUID.randomUUID(), r, REPORT_CREATED);
                lifecycle.applyEvent(UUID.randomUUID(), r, ANALYSIS_COMPLETED);
            }
            UUID caseA = db.queryForObject("SELECT id FROM workflow.workflow_cases WHERE report_id = ?", UUID.class, reportA);
            UUID caseB = db.queryForObject("SELECT id FROM workflow.workflow_cases WHERE report_id = ?", UUID.class, reportB);

            // 1. Record duplicate {B, A}, then reverse {A, B} -> MUST produce ONE deduplicated candidate row (no self-link)
            dupService.recordCandidatesFromAnalysis(reportB, analysisEnvelope(reportB, reportA, 14.2, true, "LIKELY_DUPLICATE"));
            dupService.recordCandidatesFromAnalysis(reportA, analysisEnvelope(reportA, reportB, 14.2, true, "LIKELY_DUPLICATE"));
            dupService.recordCandidatesFromAnalysis(reportA, analysisEnvelope(reportA, reportA, 0.0, true, "LIKELY_DUPLICATE")); // self-link ignored
            assertEquals(1, db.queryForObject("SELECT count(*) FROM workflow.duplicate_candidates", Integer.class));

            // 2. Authorization checks: AGENT and CITIZEN denied (403); MANAGER succeeds (200)
            assertEquals(403, send(http, base, agentJwt, "GET", "/workflow/cases/" + caseB + "/duplicates", null).statusCode());
            assertEquals(403, send(http, base, citizenJwt, "GET", "/workflow/cases/" + caseB + "/duplicates", null).statusCode());

            var listResp = send(http, base, managerJwt, "GET", "/workflow/cases/" + caseB + "/duplicates", null);
            assertEquals(200, listResp.statusCode());
            JsonNode listJson = JSON.readTree(listResp.body());
            assertEquals(1, listJson.path("candidates").size());
            UUID dupAB = UUID.fromString(listJson.path("candidates").get(0).path("id").asText());
            assertEquals(reportA.toString(), listJson.path("candidates").get(0).path("otherReportId").asText());
            assertTrue(listJson.path("candidates").get(0).path("exactImageMatch").asBoolean());
            assertEquals("LIKELY_DUPLICATE", listJson.path("candidates").get(0).path("geminiAssessment").asText());

            assertEquals(403, send(http, base, agentJwt, "POST", "/workflow/duplicates/" + dupAB + "/merge", Map.of("reason", "Nope")).statusCode());
            assertEquals(403, send(http, base, citizenJwt, "POST", "/workflow/duplicates/" + dupAB + "/dismiss", Map.of("reason", "Nope")).statusCode());

            // 3. Authorized merge (canonical = reportA, merged = reportB) + idempotent repeat + non-destructive check
            var mergeResp = send(http, base, managerJwt, "POST", "/workflow/duplicates/" + dupAB + "/merge",
                    Map.of("canonicalReportId", reportA.toString(), "reason", "Même nid-de-poule confirmé"));
            assertEquals(200, mergeResp.statusCode());
            JsonNode mergeJson = JSON.readTree(mergeResp.body());
            assertEquals("MERGED", mergeJson.path("decision").asText());
            assertEquals(reportA.toString(), mergeJson.path("canonicalReportId").asText());
            assertEquals(reportB.toString(), mergeJson.path("mergedReportId").asText());

            // Idempotent repeat returns 200 without creating duplicate audit or outbox rows
            assertEquals(200, send(http, base, managerJwt, "POST", "/workflow/duplicates/" + dupAB + "/merge",
                    Map.of("canonicalReportId", reportA.toString(), "reason", "Même nid-de-poule confirmé")).statusCode());
            assertEquals(1, db.queryForObject("SELECT count(*) FROM workflow.duplicate_review_audit WHERE duplicate_candidate_id = ?", Integer.class, dupAB));
            assertEquals(1, db.queryForObject("SELECT count(*) FROM workflow.event_outbox WHERE routing_key = 'workflow.duplicates.merged'", Integer.class));
            // Non-destructive: BOTH cases still exist and neither was auto-rejected!
            assertEquals(2, db.queryForObject("SELECT count(*) FROM workflow.workflow_cases WHERE report_id IN (?, ?) AND status <> 'REJECTED'", Integer.class, reportA, reportB));

            // Dismissing an already-confirmed duplicate -> 409 conflict
            assertEquals(409, send(http, base, managerJwt, "POST", "/workflow/duplicates/" + dupAB + "/dismiss", Map.of("reason", "Too late")).statusCode());

            // Late AI update for {A, B} MUST NOT overwrite CONFIRMED_DUPLICATE!
            dupService.recordCandidatesFromAnalysis(reportB, analysisEnvelope(reportB, reportA, 14.2, false, "DIFFERENT_INCIDENT"));
            assertEquals("CONFIRMED_DUPLICATE", db.queryForObject("SELECT review_status FROM workflow.duplicate_candidates WHERE id = ?", String.class, dupAB));

            // 4. Circular / chain conflict prevention: B is already merged into A, so merging C into B MUST fail with 409!
            dupService.recordCandidatesFromAnalysis(reportC, analysisEnvelope(reportC, reportB, 9.0, false, "POSSIBLE_DUPLICATE"));
            UUID dupCB = db.queryForObject(
                    "SELECT id FROM workflow.duplicate_candidates WHERE source_report_id = ? AND candidate_report_id = ?",
                    UUID.class, reportC, reportB);
            assertEquals(409, send(http, base, managerJwt, "POST", "/workflow/duplicates/" + dupCB + "/merge",
                    Map.of("canonicalReportId", reportB.toString(), "reason", "Chain attempt")).statusCode());

            // 5. Concurrent review operations on {D, C}: one merge vs one dismiss -> exactly one 200 and one 409!
            dupService.recordCandidatesFromAnalysis(reportD, analysisEnvelope(reportD, reportC, 20.0, false, "POSSIBLE_DUPLICATE"));
            UUID dupDC = db.queryForObject(
                    "SELECT id FROM workflow.duplicate_candidates WHERE source_report_id = ? AND candidate_report_id = ?",
                    UUID.class, reportD, reportC);
            try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
                Callable<Integer> cMerge = () -> send(http, base, managerJwt, "POST", "/workflow/duplicates/" + dupDC + "/merge",
                        Map.of("canonicalReportId", reportC.toString(), "reason", "Concurrent merge")).statusCode();
                Callable<Integer> cDismiss = () -> send(http, base, adminJwt, "POST", "/workflow/duplicates/" + dupDC + "/dismiss",
                        Map.of("reason", "Concurrent dismiss")).statusCode();
                var results = pool.invokeAll(List.of(cMerge, cDismiss));
                var codes = List.of(results.get(0).get(), results.get(1).get()).stream().sorted().toList();
                assertEquals(List.of(200, 409), codes, "Concurrent merge/dismiss must resolve cleanly to one 200 and one 409");
            }
            assertEquals(1, db.queryForObject("SELECT count(*) FROM workflow.duplicate_review_audit WHERE duplicate_candidate_id = ?", Integer.class, dupDC));
            assertEquals(caseA != null, true);
        } finally {
            upstream.stop(0);
        }
    }

    private static String analysisEnvelope(UUID sourceId, UUID candidateId, double dist, boolean exactMatch, String assessment) throws Exception {
        return JSON.writeValueAsString(Map.of(
                "eventId", UUID.randomUUID().toString(),
                "eventType", "AIAnalysisCompleted",
                "schemaVersion", 1,
                "occurredAt", Instant.now().toString(),
                "producer", "ai-service",
                "correlationId", sourceId.toString(),
                "data", Map.of(
                        "reportId", sourceId.toString(),
                        "modelVersion", "efficientnet_b0_cls_v1",
                        "possibleDuplicate", true,
                        "similarReports", List.of(Map.of("reportId", candidateId.toString(), "imageSimilarity", exactMatch ? 1.0 : 0.0, "textSimilarity", 0.5, "distanceMeters", dist)),
                        "duplicateCandidates", List.of(Map.ofEntries(
                                Map.entry("sourceReportId", sourceId.toString()),
                                Map.entry("candidateReportId", candidateId.toString()),
                                Map.entry("distanceMeters", dist),
                                Map.entry("timeDifferenceSeconds", 1800),
                                Map.entry("exactImageMatch", exactMatch),
                                Map.entry("matchedHashCount", exactMatch ? 1 : 0),
                                Map.entry("geminiAssessment", assessment),
                                Map.entry("geminiStatus", "ASSESSED"),
                                Map.entry("geminiComparison", Map.of(
                                        "assessment", assessment,
                                        "visibleSimilarities", List.of("Same curb crack"),
                                        "visibleDifferences", List.of("Different camera angle"),
                                        "explanation", "Likely same physical incident"
                                )),
                                Map.entry("modelVersion", "gemini-3.5-flash-lite"),
                                Map.entry("detectedAt", Instant.now().toString())
                        ))
                )));
    }

    private static void reply(com.sun.net.httpserver.HttpExchange ex, int status, String body) throws java.io.IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "application/json");
        ex.sendResponseHeaders(status, bytes.length);
        try (var out = ex.getResponseBody()) { out.write(bytes); }
    }

    private static String token(RSAKey key, UUID sub, String role) throws Exception {
        var now = Instant.now();
        var jwt = new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.getKeyID()).build(),
                new JWTClaimsSet.Builder().issuer("https://auth.example.test").audience("dup-test")
                        .subject(sub.toString()).issueTime(Date.from(now)).expirationTime(Date.from(now.plusSeconds(600)))
                        .claim("roles", List.of(role)).build());
        jwt.sign(new RSASSASigner(key));
        return jwt.serialize();
    }

    private static HttpResponse<String> send(HttpClient http, String base, String jwt, String method, String path, Object body) throws Exception {
        var req = HttpRequest.newBuilder(URI.create(base + path)).header("Authorization", "Bearer " + jwt);
        if (body != null) {
            req.header("Content-Type", "application/json")
                    .method(method, HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(body)));
        } else {
            req.method(method, HttpRequest.BodyPublishers.noBody());
        }
        return http.send(req.build(), HttpResponse.BodyHandlers.ofString());
    }
}
