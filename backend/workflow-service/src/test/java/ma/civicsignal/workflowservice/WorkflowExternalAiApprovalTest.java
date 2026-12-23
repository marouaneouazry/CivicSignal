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
import java.util.concurrent.ConcurrentHashMap;
import ma.civicsignal.workflowservice.config.AiReassessmentSecurity;
import ma.civicsignal.workflowservice.service.WorkflowDuplicateService;
import ma.civicsignal.workflowservice.service.WorkflowExternalAiService;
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
class WorkflowExternalAiApprovalTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final Map<UUID, Map<String, Object>> STAFF = new ConcurrentHashMap<>();

    @Container
    static final PostgreSQLContainer POSTGRES = new PostgreSQLContainer("postgres:17.12")
            .withDatabaseName("workflow_db")
            .withUsername("workflow_test")
            .withPassword(UUID.randomUUID().toString());

    @Test
    void enforcesAuthorizationHashBindingInvalidationReassessmentPreservationAndWorkloadSecurity(@TempDir Path keys) throws Exception {
        var userKey = new RSAKeyGenerator(2048).keyID("ext-user").generate();
        var wfWorkload = new RSAKeyGenerator(2048).keyID("ext-wf").generate();
        var aiWorkload = new RSAKeyGenerator(2048).keyID("ext-ai").generate();
        Path wfPrivFile = Files.writeString(keys.resolve("wf-priv.json"), wfWorkload.toJSONString());
        Path aiPubFile = Files.writeString(keys.resolve("ai-pub.json"), aiWorkload.toPublicJWK().toJSONString());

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
                "--civicsignal.ai-reassessment.enabled=true",
                "--AI_WORKLOAD_PUBLIC_JWK_FILE=" + aiPubFile,
                "--AUTH_JWKS_URI=" + url + "/jwks",
                "--AUTH_JWT_ISSUER=https://auth.example.test",
                "--AUTH_JWT_AUDIENCE=ext-test",
                "--WORKFLOW_AUTH_URL=" + url,
                "--WORKFLOW_REPORT_URL=" + url,
                "--WORKFLOW_DIRECTORY_PRIVATE_JWK_FILE=" + wfPrivFile);
             var http = HttpClient.newHttpClient()) {

            String base = "http://127.0.0.1:" + ((WebServerApplicationContext) app).getWebServer().getPort();
            var db = app.getBean(JdbcTemplate.class);
            var lifecycle = app.getBean(WorkflowLifecycle.class);
            var externalAi = app.getBean(WorkflowExternalAiService.class);
            var dupService = app.getBean(WorkflowDuplicateService.class);

            UUID adminId = UUID.randomUUID(), managerId = UUID.randomUUID(), agentId = UUID.randomUUID(), citizenId = UUID.randomUUID();
            STAFF.put(adminId, Map.of("id", adminId, "enabled", true, "roles", List.of("ADMIN")));
            String adminJwt = userToken(userKey, adminId, "ADMIN");
            var deptResp = send(http, base, adminJwt, "POST", "/departments", Map.of("name", "Voirie"));
            assertEquals(201, deptResp.statusCode());
            UUID deptId = UUID.fromString(JSON.readTree(deptResp.body()).path("id").asText());
            STAFF.put(managerId, Map.of("id", managerId, "enabled", true, "roles", List.of("MANAGER"), "departmentId", deptId));
            STAFF.put(agentId, Map.of("id", agentId, "enabled", true, "roles", List.of("AGENT"), "departmentId", deptId));
            String managerJwt = userToken(userKey, managerId, "MANAGER");
            String agentJwt = userToken(userKey, agentId, "AGENT");
            String citizenJwt = userToken(userKey, citizenId, "CITIZEN");

            // Seed report A with snapshot + initial local EfficientNet analysis (unapproved privacy fallback)
            UUID reportA = UUID.randomUUID();
            UUID reportOther = UUID.randomUUID();
            String descA = "Nid-de-poule profond avenue Mohammed V";
            String photoHashA = "a".repeat(64);
            String descHashA = WorkflowExternalAiService.sha256Hex(descA);

            lifecycle.applyEvent(UUID.randomUUID(), reportA, REPORT_CREATED, reportA);
            externalAi.recordReportSnapshot(reportA, JSON.writeValueAsString(Map.of(
                    "eventId", UUID.randomUUID().toString(), "eventType", "ReportCreated", "schemaVersion", 1,
                    "occurredAt", "2026-12-23T12:00:00Z", "producer", "report-service", "correlationId", reportA.toString(),
                    "data", Map.of(
                            "reportId", reportA.toString(), "userId", citizenId.toString(),
                            "imageKeys", List.of("reports/" + reportA + "/p1.jpg"),
                            "latitude", 33.57, "longitude", -7.58,
                            "description", descA, "citizenCategoryCode", "WASTE",
                            "createdAt", "2026-12-23T12:00:00Z"
                    ))));
            lifecycle.applyEvent(UUID.randomUUID(), reportA, ANALYSIS_COMPLETED, reportA);
            UUID initialEventId = UUID.randomUUID();
            String initialAnalysis = JSON.writeValueAsString(Map.of(
                    "eventId", initialEventId.toString(), "eventType", "AIAnalysisCompleted", "schemaVersion", 1,
                    "occurredAt", "2026-12-23T12:00:05Z", "producer", "ai-service", "correlationId", reportA.toString(),
                    "data", Map.of(
                            "reportId", reportA.toString(),
                            "predictedCategory", Map.of("code", "POTHOLE", "confidence", 0.96),
                            "predictedSeverity", Map.of(),
                            "citizenCategoryCode", "WASTE",
                            "categoryDisagreement", Map.of("disagreement", true),
                            "severityAssessment", Map.of("status", "EXTERNAL_PROCESSING_NOT_APPROVED"),
                            "contentHashes", Map.of("photoSha256s", List.of(photoHashA), "descriptionSha256", descHashA),
                            "similarReports", List.of(), "possibleDuplicate", false, "modelVersion", "efficientnet_b0_cls_v1"
                    )));
            db.update("INSERT INTO workflow.analysis_inbox(event_id, report_id, body) VALUES (?, ?, ?)",
                    initialEventId, reportA, initialAnalysis);
            UUID caseA = db.queryForObject("SELECT id FROM workflow.workflow_cases WHERE report_id = ?", UUID.class, reportA);

            // Also seed a confirmed duplicate candidate on reportA to ensure reassessment never overwrites it
            lifecycle.applyEvent(UUID.randomUUID(), reportOther, REPORT_CREATED, reportOther);
            dupService.recordCandidatesFromAnalysis(reportA, JSON.writeValueAsString(Map.of(
                    "eventType", "AIAnalysisCompleted", "occurredAt", "2026-12-23T12:00:05Z",
                    "data", Map.of("modelVersion", "local", "duplicateCandidates", List.of(Map.of(
                            "candidateReportId", reportOther.toString(), "distanceMeters", 12.0,
                            "timeDifferenceSeconds", 60, "exactImageMatch", true, "matchedHashCount", 1,
                            "geminiStatus", "EXTERNAL_PROCESSING_NOT_APPROVED", "detectedAt", "2026-12-23T12:00:05Z"
                    ))))));
            UUID dupCandId = db.queryForObject("SELECT id FROM workflow.duplicate_candidates WHERE source_report_id = ?", UUID.class, reportA);
            assertEquals(200, send(http, base, managerJwt, "POST", "/workflow/duplicates/" + dupCandId + "/merge",
                    Map.of("reason", "Confirmé manuellement", "canonicalReportId", reportOther.toString())).statusCode());

            // 1. Unauthorized users (CITIZEN, AGENT) get 403 Forbidden
            assertEquals(403, send(http, base, citizenJwt, "GET", "/workflow/cases/" + caseA + "/external-ai-approval", null).statusCode());
            assertEquals(403, send(http, base, agentJwt, "GET", "/workflow/cases/" + caseA + "/external-ai-approval", null).statusCode());
            var validApprovalPayload = Map.of(
                    "approvalBasis", "MANUALLY_REVIEWED_NON_SENSITIVE",
                    "confirmedAllPhotosReviewed", true,
                    "confirmedDescriptionReviewed", true,
                    "confirmedNoSensitiveData", true,
                    "reviewedPhotoSha256s", List.of(photoHashA),
                    "reviewedDescriptionSha256", descHashA,
                    "reason", "Photos sans visage ni plaque",
                    "requestAnalysis", true
            );
            assertEquals(403, send(http, base, citizenJwt, "POST", "/workflow/cases/" + caseA + "/external-ai-approval", validApprovalPayload).statusCode());
            assertEquals(403, send(http, base, agentJwt, "POST", "/workflow/cases/" + caseA + "/external-ai-approval", validApprovalPayload).statusCode());

            // 2. Initial state for manager is AWAITING_APPROVAL
            var stateBefore = send(http, base, managerJwt, "GET", "/workflow/cases/" + caseA + "/external-ai-approval", null);
            assertEquals(200, stateBefore.statusCode());
            JsonNode beforeJson = JSON.readTree(stateBefore.body());
            assertEquals("AWAITING_APPROVAL", beforeJson.path("displayState").asText());
            assertTrue(beforeJson.path("canApprove").asBoolean());

            // 3. Missing explicit confirmation checkbox -> 400 Bad Request
            assertEquals(400, send(http, base, managerJwt, "POST", "/workflow/cases/" + caseA + "/external-ai-approval", Map.of(
                    "approvalBasis", "MANUALLY_REVIEWED_NON_SENSITIVE",
                    "confirmedAllPhotosReviewed", true,
                    "confirmedDescriptionReviewed", true,
                    "confirmedNoSensitiveData", false
            )).statusCode());

            // 4. Mismatched reviewed hash -> 409 Conflict
            assertEquals(409, send(http, base, managerJwt, "POST", "/workflow/cases/" + caseA + "/external-ai-approval", Map.of(
                    "approvalBasis", "MANUALLY_REVIEWED_NON_SENSITIVE",
                    "confirmedAllPhotosReviewed", true,
                    "confirmedDescriptionReviewed", true,
                    "confirmedNoSensitiveData", true,
                    "reviewedPhotoSha256s", List.of("b".repeat(64)),
                    "reviewedDescriptionSha256", descHashA
            )).statusCode());

            // 5. Authorized manager approves + requests async Gemini assessment
            var approvedResp = send(http, base, managerJwt, "POST", "/workflow/cases/" + caseA + "/external-ai-approval", validApprovalPayload);
            assertEquals(200, approvedResp.statusCode());
            JsonNode approvedJson = JSON.readTree(approvedResp.body());
            assertEquals("PENDING_ANALYSIS", approvedJson.path("displayState").asText());
            assertEquals("REQUESTED", approvedJson.path("approvalStatus").asText());
            String approvalId = approvedJson.path("approvalId").asText();

            // Repeated identical approval is idempotent (same approvalId)
            var idempResp = send(http, base, managerJwt, "POST", "/workflow/cases/" + caseA + "/external-ai-approval", validApprovalPayload);
            assertEquals(200, idempResp.statusCode());
            assertEquals(approvalId, JSON.readTree(idempResp.body()).path("approvalId").asText());

            // 6. Internal RS256 machine endpoint rejects user JWT & wrong scope, accepts valid AI workload JWT
            assertEquals(401, send(http, base, managerJwt, "GET", "/internal/workflow/external-ai-requests/pending", null).statusCode());
            String badScopeJwt = aiToken(aiWorkload, "reports:nearby");
            assertEquals(401, send(http, base, badScopeJwt, "GET", "/internal/workflow/external-ai-requests/pending", null).statusCode());
            String goodAiJwt = aiToken(aiWorkload, AiReassessmentSecurity.SCOPE);
            var pendingResp = send(http, base, goodAiJwt, "GET", "/internal/workflow/external-ai-requests/pending", null);
            assertEquals(200, pendingResp.statusCode());
            JsonNode pendingJson = JSON.readTree(pendingResp.body());
            assertEquals(1, pendingJson.path("tasks").size());
            assertEquals(approvalId, pendingJson.path("tasks").get(0).path("approvalId").asText());
            assertTrue(pendingJson.path("approvedCandidates").has(reportA.toString()));

            // 7. Provider failure outcome transitions to FAILED (UNAVAILABLE) and allows authorized retry
            UUID failEventId = UUID.randomUUID();
            assertTrue(externalAi.applyReassessmentCompleted(failEventId, reportA, JSON.writeValueAsString(Map.of(
                    "eventId", failEventId.toString(), "eventType", "AIAnalysisCompleted", "schemaVersion", 1,
                    "occurredAt", "2026-12-23T12:01:00Z", "producer", "ai-service", "correlationId", reportA.toString(),
                    "data", Map.of(
                            "reportId", reportA.toString(), "reassessment", true, "approvalId", approvalId,
                            "predictedCategory", Map.of("code", "OTHER", "confidence", 0.5),
                            "severityAssessment", Map.of("status", "PROVIDER_UNAVAILABLE", "justification", "Indisponible"),
                            "costEstimate", Map.of("available", false, "currency", "MAD"),
                            "similarReports", List.of(), "possibleDuplicate", false, "modelVersion", "efficientnet_b0_cls_v1"
                    )))));
            var afterFail = JSON.readTree(send(http, base, managerJwt, "GET", "/workflow/cases/" + caseA + "/external-ai-approval", null).body());
            assertEquals("UNAVAILABLE", afterFail.path("displayState").asText());
            assertTrue(afterFail.path("canRequestReassessment").asBoolean());

            // Retry reassessment
            var retryResp = send(http, base, managerJwt, "POST", "/workflow/cases/" + caseA + "/external-ai-reassessment", null);
            assertEquals(200, retryResp.statusCode());
            assertEquals("PENDING_ANALYSIS", JSON.readTree(retryResp.body()).path("displayState").asText());

            // 8. Successful Gemini reassessment persists severity & cost, preserves original EfficientNet/citizen category & confirmed duplicate link!
            UUID okEventId = UUID.randomUUID();
            assertTrue(externalAi.applyReassessmentCompleted(okEventId, reportA, JSON.writeValueAsString(Map.of(
                    "eventId", okEventId.toString(), "eventType", "AIAnalysisCompleted", "schemaVersion", 1,
                    "occurredAt", "2026-12-23T12:02:00Z", "producer", "ai-service", "correlationId", reportA.toString(),
                    "data", Map.ofEntries(
                            Map.entry("reportId", reportA.toString()),
                            Map.entry("reassessment", true),
                            Map.entry("approvalId", approvalId),
                            Map.entry("predictedCategory", Map.of("code", "STREETLIGHT", "confidence", 0.1)), // must NOT overwrite original POTHOLE!
                            Map.entry("predictedSeverity", Map.of("level", "HIGH")),
                            Map.entry("severityAssessment", Map.of("status", "ASSESSED", "severity", "HIGH", "justification", "Danger voirie")),
                            Map.entry("costEstimate", Map.of("available", true, "currency", "MAD", "minimum", "500.00", "maximum", "1500.00")),
                            Map.entry("duplicateCandidates", List.of(Map.of(
                                    "candidateReportId", reportOther.toString(), "distanceMeters", 12.0,
                                    "timeDifferenceSeconds", 60, "exactImageMatch", true, "matchedHashCount", 1,
                                    "geminiAssessment", "DIFFERENT_INCIDENT", "geminiStatus", "ASSESSED", "detectedAt", "2026-12-23T12:02:00Z"
                            ))),
                            Map.entry("similarReports", List.of()),
                            Map.entry("possibleDuplicate", true),
                            Map.entry("modelVersion", "efficientnet_b0_cls_v1")
                    )))));
            var afterOk = JSON.readTree(send(http, base, managerJwt, "GET", "/workflow/cases/" + caseA + "/external-ai-approval", null).body());
            assertEquals("COMPLETED", afterOk.path("displayState").asText());

            // Verify original EfficientNet category (POTHOLE) & citizen category (WASTE) were preserved!
            var caseView = JSON.readTree(send(http, base, managerJwt, "GET", "/workflow/cases?reportId=" + reportA, null).body());
            assertEquals("POTHOLE", caseView.path("analysis").path("predictedCategory").path("code").asText());
            assertEquals("WASTE", caseView.path("analysis").path("citizenCategoryCode").asText());
            assertEquals("HIGH", caseView.path("analysis").path("predictedSeverity").path("level").asText());
            assertEquals("AWAITING_VALIDATION", caseView.path("status").asText());
            // Verify confirmed duplicate link was NOT overwritten!
            String dupStatus = db.queryForObject("SELECT review_status FROM workflow.duplicate_candidates WHERE id = ?", String.class, dupCandId);
            assertEquals("CONFIRMED_DUPLICATE", dupStatus);

            // 9. Modifying report description after approval invalidates approval!
            db.update("UPDATE workflow.report_event_snapshots SET description = 'Texte modifié avec nom personnel' WHERE report_id = ?", reportA);
            var afterModify = JSON.readTree(send(http, base, managerJwt, "GET", "/workflow/cases/" + caseA + "/external-ai-approval", null).body());
            assertEquals("INVALIDATED_CONTENT_CHANGED", afterModify.path("displayState").asText());
            assertEquals(409, send(http, base, managerJwt, "POST", "/workflow/cases/" + caseA + "/external-ai-reassessment", null).statusCode());

            // 10. Resolved case refuses external AI approval (409)
            db.update("INSERT INTO workflow.assignments(id, case_id, department_id, agent_id, assigned_by) VALUES (?, ?, ?, ?, ?)",
                    UUID.randomUUID(), caseA, deptId, agentId, managerId);
            db.update("UPDATE workflow.workflow_cases SET status = 'RESOLVED', validated_by = ?, validated_at = NOW(), assigned_agent_id = ? WHERE id = ?",
                    managerId, agentId, caseA);
            assertEquals(409, send(http, base, managerJwt, "POST", "/workflow/cases/" + caseA + "/external-ai-approval", validApprovalPayload).statusCode());

            // 11. ACADEMIC_AUTO mode removes manual approval checkboxes and reports IN_PROGRESS / PARTIAL / COMPLETED
            var autoService = new WorkflowExternalAiService(
                    db,
                    JSON,
                    app.getBean(ma.civicsignal.workflowservice.service.StaffDirectory.class),
                    app.getBean(ma.civicsignal.workflowservice.service.EligibilityReservations.class),
                    app.getBean(ma.civicsignal.workflowservice.service.WorkflowDuplicateService.class),
                    "ACADEMIC_AUTO");
            var jwtDecoder = app.getBean(org.springframework.security.oauth2.jwt.JwtDecoder.class);
            var managerSpringJwt = jwtDecoder.decode(managerJwt);

            // Case in UNDER_ANALYSIS with no analysis_inbox entry yet -> IN_PROGRESS
            UUID reportAuto = UUID.randomUUID();
            UUID caseAuto = UUID.randomUUID();
            db.update("INSERT INTO workflow.workflow_cases(id, report_id, status) VALUES (?, ?, 'UNDER_ANALYSIS')", caseAuto, reportAuto);
            var inProgressView = autoService.getForCase(managerSpringJwt, caseAuto);
            assertEquals("ACADEMIC_AUTO", inProgressView.processingMode());
            assertEquals("IN_PROGRESS", inProgressView.displayState());
            assertFalse(inProgressView.canApprove());
            assertFalse(inProgressView.canRequestReassessment());

            // After local-only analysis (declined consent / partial) -> PARTIAL
            db.update("INSERT INTO workflow.analysis_inbox(event_id, report_id, body) VALUES (?, ?, ?)",
                    UUID.randomUUID(), reportAuto, JSON.writeValueAsString(Map.of(
                            "eventId", UUID.randomUUID().toString(), "eventType", "AIAnalysisCompleted", "schemaVersion", 1,
                            "occurredAt", "2026-12-23T13:00:00Z", "producer", "ai-service", "correlationId", reportAuto.toString(),
                            "data", Map.of("reportId", reportAuto.toString(),
                                    "predictedCategory", Map.of("code", "POTHOLE", "confidence", 0.96),
                                    "severityAssessment", Map.of("status", "EXTERNAL_PROCESSING_NOT_APPROVED"),
                                    "similarReports", List.of(), "modelVersion", "efficientnet_b0_cls_v1"))));
            var partialView = autoService.getForCase(managerSpringJwt, caseAuto);
            assertEquals("ACADEMIC_AUTO", partialView.processingMode());
            assertEquals("PARTIAL", partialView.displayState());
            assertFalse(partialView.canApprove());

            // Existing case with ASSESSED Gemini outcome -> COMPLETED
            var completedView = autoService.getForCase(managerSpringJwt, caseA);
            assertEquals("ACADEMIC_AUTO", completedView.processingMode());
            assertEquals("COMPLETED", completedView.displayState());
            assertFalse(completedView.canApprove());
        } finally {
            upstream.stop(0);
        }
    }

    private static String userToken(RSAKey key, UUID subject, String role) throws Exception {
        var now = Instant.now();
        var jwt = new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.getKeyID()).build(),
                new JWTClaimsSet.Builder()
                        .issuer("https://auth.example.test").audience("ext-test")
                        .subject(subject.toString()).claim("roles", List.of(role))
                        .issueTime(Date.from(now)).expirationTime(Date.from(now.plusSeconds(300))).build());
        jwt.sign(new RSASSASigner(key));
        return jwt.serialize();
    }

    private static String aiToken(RSAKey key, String scope) throws Exception {
        var now = Instant.now();
        var jwt = new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.getKeyID()).build(),
                new JWTClaimsSet.Builder()
                        .issuer(AiReassessmentSecurity.ISSUER).audience(AiReassessmentSecurity.AUDIENCE)
                        .subject(AiReassessmentSecurity.SUBJECT).claim("scope", scope)
                        .issueTime(Date.from(now)).expirationTime(Date.from(now.plusSeconds(30))).build());
        jwt.sign(new RSASSASigner(key));
        return jwt.serialize();
    }

    private static HttpResponse<String> send(HttpClient http, String base, String jwt, String method, String path, Object body) throws Exception {
        var req = HttpRequest.newBuilder(URI.create(base + path)).header("Authorization", "Bearer " + jwt);
        if (body == null) {
            req.method(method, HttpRequest.BodyPublishers.noBody());
        } else {
            req.header("Content-Type", "application/json")
                    .method(method, HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(body)));
        }
        return http.send(req.build(), HttpResponse.BodyHandlers.ofString());
    }

    private static void reply(com.sun.net.httpserver.HttpExchange ex, int status, String body) throws java.io.IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "application/json");
        ex.sendResponseHeaders(status, bytes.length);
        try (var out = ex.getResponseBody()) {
            out.write(bytes);
        }
    }
}
