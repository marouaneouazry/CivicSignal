package ma.civicsignal.workflowservice;

import static org.junit.jupiter.api.Assertions.*;
import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.Trigger.*;
import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.crypto.RSASSAVerifier;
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
import java.time.Duration;
import java.time.Instant;
import java.util.Date;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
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
class WorkflowReviewTest {
    @Container
    static final PostgreSQLContainer POSTGRES=new PostgreSQLContainer("postgres:17.12")
            .withDatabaseName("workflow_db").withUsername("workflow_test").withPassword(UUID.randomUUID().toString());
    private static final JsonMapper JSON=JsonMapper.builder().build();
    private static final Map<UUID,Map<String,Object>> STAFF=new ConcurrentHashMap<>();

    @Test
    void reviewAssignReassignResolveWithScopedRolesAndAtomicEvents(@TempDir Path keys) throws Exception {
        var userKey=new RSAKeyGenerator(2048).keyID("test-user").generate();
        var workload=new RSAKeyGenerator(2048).keyID("test-workload").generate();
        var authWorkload = new RSAKeyGenerator(2048).keyID("test-auth-guard").generate();
        var authGuardKey = Files.writeString(keys.resolve("auth-guard-public.json"), authWorkload.toPublicJWK().toJSONString());
        var keyFile=Files.writeString(keys.resolve("workflow-private.json"),workload.toJSONString());
        var directoryPause = new AtomicReference<DirectoryPause>();
        var upstream=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        upstream.createContext("/jwks",e->reply(e,200,new JWKSet(userKey.toPublicJWK()).toString()));
        upstream.createContext("/internal/workflow/staff/",e->{
            try {
                var token=SignedJWT.parse(e.getRequestHeaders().getFirst("Authorization").substring(7));
                assertTrue(token.verify(new RSASSAVerifier(workload.toPublicJWK())));
                assertEquals("staff:read",token.getJWTClaimsSet().getStringClaim("scope"));
                assertEquals(List.of("civicsignal-auth-directory"),token.getJWTClaimsSet().getAudience());
                if (e.getRequestURI().getPath().endsWith("/eligible-agents")) {
                    var query = JSON.readTree(e.getRequestBody());
                    var excluded = query.path("excluded").valueStream().map(JsonNode::asText).toList();
                    var items = STAFF.values().stream().filter(staff -> List.of("AGENT").equals(staff.get("roles"))
                            && Boolean.TRUE.equals(staff.get("enabled"))
                            && query.path("departmentId").asText().equals(staff.get("departmentId").toString())
                            && !excluded.contains(staff.get("id").toString()))
                            .map(staff -> Map.of("id", staff.get("id"), "firstName", "Test", "lastName", "Agent"))
                            .sorted(java.util.Comparator.comparing(item -> item.get("id").toString())).toList();
                    int page = query.path("page").asInt(), size = query.path("size").asInt();
                    reply(e,200,JSON.writeValueAsString(Map.of("items", items.stream().skip((long)page*size).limit(size).toList(),
                            "page", page, "size", size, "totalItems", items.size(), "totalPages", Math.ceilDiv(items.size(), size))));
                    return;
                }
                var id=UUID.fromString(e.getRequestURI().getPath().substring("/internal/workflow/staff/".length()));
                var staff=STAFF.get(id);
                var pause = directoryPause.get();
                if (pause != null && pause.staffId().equals(id) && directoryPause.compareAndSet(pause, null)) {
                    pause.entered().countDown();
                    assertTrue(pause.release().await(4, TimeUnit.SECONDS), "Directory fixture barrier timed out");
                }
                reply(e,staff==null?404:200,staff==null?"{}":JSON.writeValueAsString(staff));
            } catch(Exception | AssertionError ex) { reply(e,401,"{}"); }
        });
        upstream.createContext("/categories",e->{
            try {
                var token=SignedJWT.parse(e.getRequestHeaders().getFirst("Authorization").substring(7));
                assertTrue(token.verify(new RSASSAVerifier(userKey.toPublicJWK())));
                reply(e,200,"[{\"code\":\"POTHOLE\",\"active\":true},{\"code\":\"INACTIVE\",\"active\":false}]");
            } catch(Exception | AssertionError ex) { reply(e,401,"{}"); }
        });
        upstream.start();
        String url="http://127.0.0.1:"+upstream.getAddress().getPort();
        try (var app=new SpringApplicationBuilder(WorkflowServiceApplication.class).run(
                "--spring.datasource.url="+POSTGRES.getJdbcUrl(),"--spring.datasource.username="+POSTGRES.getUsername(),
                "--spring.datasource.password="+POSTGRES.getPassword(),"--server.port=0","--eureka.client.enabled=false",
                "--spring.cloud.discovery.enabled=false","--civicsignal.messaging.enabled=false","--AUTH_JWKS_URI="+url+"/jwks",
                "--AUTH_JWT_ISSUER=https://auth.example.test","--AUTH_JWT_AUDIENCE=test-workflow",
                "--WORKFLOW_ANALYSIS_TIMEOUT_SECONDS=3600",
                "--WORKFLOW_AUTH_URL="+url,"--WORKFLOW_REPORT_URL="+url,"--WORKFLOW_DIRECTORY_PRIVATE_JWK_FILE="+keyFile,
                "--civicsignal.eligibility.enabled=true","--AUTH_ELIGIBILITY_PUBLIC_JWK_FILE="+authGuardKey);
             var http=HttpClient.newHttpClient()) {
            String base="http://127.0.0.1:"+((WebServerApplicationContext)app).getWebServer().getPort();
            var db=app.getBean(JdbcTemplate.class);var lifecycle=app.getBean(WorkflowLifecycle.class);
            UUID admin=UUID.randomUUID(),manager=UUID.randomUUID(),agent=UUID.randomUUID(),replacement=UUID.randomUUID(),other=UUID.randomUUID();
            STAFF.put(admin,Map.of("id",admin,"enabled",true,"roles",List.of("ADMIN")));
            String adm=token(userKey,admin,"ADMIN"), mgr=token(userKey,manager,"MANAGER"), ag=token(userKey,agent,"AGENT"),
                    rep=token(userKey,replacement,"AGENT"), outsider=token(userKey,other,"MANAGER");
            var department=UUID.fromString(expect(http,base,adm,"POST","/departments",Map.of("name","Roads"),201).path("id").asText());
            var otherDepartment=UUID.fromString(expect(http,base,adm,"POST","/departments",Map.of("name","Water"),201).path("id").asText());
            staff(manager,"MANAGER",department);staff(agent,"AGENT",department);staff(replacement,"AGENT",department);staff(other,"MANAGER",otherDepartment);
            expect(http,base,mgr,"POST","/departments",Map.of("name","Forbidden"),403);
            assertEquals(1,expect(http,base,mgr,"GET","/departments",null,200).path("totalItems").asInt());
            expect(http,base,adm,"PUT","/priority-rules",List.of(Map.of("categoryCode","POTHOLE","severity","LOW","basePriority","P2")),200);
            expect(http,base,mgr,"PUT","/priority-rules",List.of(),403);

            UUID report=UUID.randomUUID();
            lifecycle.applyEvent(UUID.randomUUID(),report,REPORT_CREATED);
            lifecycle.applyEvent(UUID.randomUUID(),report,ANALYSIS_FAILED);
            String id=expect(http,base,mgr,"GET","/workflow/cases?reportId="+report,null,200).path("id").asText();
            String root="/workflow/cases/"+id, review=root+"/validate", assign=root+"/assign", status=root+"/status";
            String comments = root + "/comments";
            assertEquals(0, expect(http, base, mgr, "GET", comments, null, 200).path("totalItems").asInt());
            expect(http, base, mgr, "GET", comments + "?size=101", null, 400);
            expect(http, base, mgr, "GET", "/workflow/cases/" + UUID.randomUUID() + "/comments", null, 404);
            expect(http, base, token(userKey, UUID.randomUUID(), "CITIZEN"), "GET", comments, null, 403);
            assertEquals(1,expect(http,base,mgr,"GET","/workflow/pending-validation",null,200).path("totalItems").asInt());
            expect(http,base,ag,"GET","/workflow/pending-validation",null,403);
            assertEquals(0,expect(http,base,ag,"GET","/workflow/cases",null,200).path("totalItems").asInt());
            String mapScope = "/internal/workflow/report-map-scope";
            var batch = Map.of("reportIds", List.of(report, UUID.randomUUID()));
            assertEquals(1, expect(http,base,mgr,"POST",mapScope,batch,200).size());
            assertEquals(0, expect(http,base,ag,"POST",mapScope,batch,200).size());
            expect(http,base,token(userKey, UUID.randomUUID(), "CITIZEN"),"POST",mapScope,batch,403);
            expect(http,base,ag,"GET","/workflow/cases?reportId="+report,null,403);
            expect(http,base,ag,"GET","/stats/dashboard",null,403);
            assertEquals(1,expect(http,base,mgr,"GET","/workflow/cases?status=AWAITING_VALIDATION&size=1",null,200).path("totalItems").asInt());
            assertEquals(0,expect(http,base,mgr,"GET","/workflow/cases?status=RESOLVED",null,200).path("totalItems").asInt());
            expect(http,base,mgr,"GET","/workflow/cases?size=101",null,400);
            assertEquals(1,expect(http,base,mgr,"GET","/stats/dashboard",null,200).path("byStatus").path("AWAITING_VALIDATION").asInt());
            var assignment=Map.of("departmentId",department,"agentId",agent);
            expect(http,base,mgr,"POST",assign,assignment,409);
            expect(http,base,mgr,"PUT",review,Map.of("decision","REJECT"),400);
            expect(http,base,mgr,"PUT",review,Map.of("decision","APPROVE"),400);
            expect(http,base,mgr,"PUT",review,Map.of("decision","APPROVE","categoryCode","INACTIVE","severity","LOW"),400);
            expect(http,base,mgr,"PUT",review,Map.of("decision","APPROVE","categoryCode","POTHOLE","severity","LOW","priority","P1"),400);
            var corrected=expect(http,base,mgr,"PUT",review,Map.of("decision","CORRECT","categoryCode","POTHOLE","severity","LOW","reason","Synthetic review"),200);
            assertEquals("P2",corrected.path("priority").asText());
            expect(http,base,mgr,"POST",assign,assignment,409);
            var approved=expect(http,base,mgr,"PUT",review,Map.of("decision","APPROVE","priority","P1","reason","Priority override"),200);
            assertEquals("P1",approved.path("priority").asText());
            assertEquals(manager.toString(),approved.path("validatedBy").asText());
            expect(http,base,mgr,"PUT",review,Map.of("decision","APPROVE","priority","P1","reason","Priority override"),200);
            expect(http,base,outsider,"POST",assign,assignment,403);
            expect(http,base,mgr,"POST",assign,Map.of("departmentId",department,"agentId",manager),400);
            var first=expect(http,base,mgr,"POST",assign,assignment,201);
            assertEquals(first.path("id").asText(),expect(http,base,mgr,"POST",assign,assignment,201).path("id").asText());
            var firstNote = expect(http, base, ag, "POST", comments, Map.of("message", "Initial site note"), 201);
            expect(http,base,outsider,"GET","/workflow/cases?reportId="+report,null,403);
            expect(http, base, outsider, "GET", comments, null, 403);
            var second=expect(http,base,mgr,"POST",assign,Map.of("departmentId",department,"agentId",replacement),201);
            assertEquals(0, expect(http,base,ag,"POST",mapScope,batch,200).size());
            assertEquals(0, expect(http,base,outsider,"POST",mapScope,batch,200).size());
            assertEquals(1, expect(http,base,adm,"POST",mapScope,batch,200).size());
            expect(http,base,adm,"POST",mapScope,Map.of("reportIds",java.util.Collections.nCopies(1001,report)),400);
            var point = expect(http,base,rep,"POST",mapScope,Map.of("reportIds", List.of(report), "departmentId",department),200);
            assertEquals(report.toString(), point.get(0).path("reportId").asText());
            assertEquals("P1", point.get(0).path("priority").asText());
            assertEquals("ASSIGNED", point.get(0).path("status").asText());
            expect(http,base,rep,"POST",mapScope,Map.of("reportIds",List.of(report),"departmentId",otherDepartment),403);
            assertNotEquals(first.path("id").asText(),second.path("id").asText());
            expect(http, base, ag, "GET", comments, null, 403);
            assertEquals(firstNote, expect(http, base, rep, "GET", comments, null, 200).path("items").get(0));
            assertEquals(0,expect(http,base,ag,"GET","/workflow/cases",null,200).path("totalItems").asInt());
            expect(http,base,ag,"GET","/workflow/cases?reportId="+report,null,403);
            assertEquals(id,expect(http,base,rep,"GET","/workflow/cases?reportId="+report,null,200).path("id").asText());
            assertEquals(id,expect(http,base,adm,"GET","/workflow/cases?reportId="+report,null,200).path("id").asText());
            staff(replacement,"AGENT",otherDepartment);
            expect(http,base,rep,"GET","/workflow/cases?reportId="+report,null,403);
            STAFF.put(replacement,Map.of("id",replacement,"enabled",false,"roles",List.of("AGENT"),"departmentId",department));
            expect(http,base,rep,"POST",mapScope,batch,403);
            expect(http,base,rep,"GET","/workflow/cases?reportId="+report,null,403);
            expect(http, base, rep, "GET", comments, null, 403);
            staff(replacement,"AGENT",department);
            var scoped=expect(http,base,rep,"GET","/workflow/cases?reportIdFilter="+report+"&status=ASSIGNED&categoryCode=POTHOLE&severity=LOW&priority=P1",null,200);
            assertEquals(1,scoped.path("totalItems").asInt());
            assertEquals(replacement.toString(),scoped.path("items").get(0).path("assignment").path("agentId").asText());
            assertEquals(0,expect(http,base,outsider,"GET","/workflow/cases",null,200).path("totalItems").asInt());
            assertEquals(0,expect(http,base,outsider,"GET","/stats/dashboard",null,200).path("totals").path("total").asInt());
            expect(http,base,outsider,"GET","/stats/dashboard?departmentId="+department,null,403);
            assertEquals(0,expect(http,base,ag,"GET","/workflow/my-assignments",null,200).path("totalItems").asInt());
            assertEquals(1,expect(http,base,rep,"GET","/workflow/my-assignments",null,200).path("totalItems").asInt());
            expect(http,base,ag,"PUT",status,Map.of("status","IN_PROGRESS"),403);
            expect(http,base,mgr,"PUT",status,Map.of("status","IN_PROGRESS"),403);
            expect(http,base,rep,"PUT",status,Map.of("status","RESOLVED"),409);
            try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
                var one=pool.submit(()->request(http,base,rep,"PUT",status,Map.of("status","IN_PROGRESS")).statusCode());
                var two=pool.submit(()->request(http,base,rep,"PUT",status,Map.of("status","IN_PROGRESS")).statusCode());
                assertEquals(List.of(200,409),java.util.stream.Stream.of(one.get(),two.get()).sorted().toList());
            }
            var secondNote = expect(http, base, rep, "POST", comments, Map.of("message", "<b>Work done</b>"), 201);
            var commentResponse = request(http, base, adm, "GET", comments, null);
            assertEquals(200, commentResponse.statusCode());
            assertEquals("no-store", commentResponse.headers().firstValue("Cache-Control").orElseThrow());
            var history = JSON.readTree(commentResponse.body());
            assertEquals(2, history.path("totalItems").asInt());
            assertEquals(firstNote, history.path("items").get(0));
            assertEquals(secondNote, history.path("items").get(1));
            assertEquals(agent.toString(), firstNote.path("authorId").asText());
            assertEquals(replacement.toString(), secondNote.path("authorId").asText());
            assertFalse(secondNote.path("createdAt").asText().isBlank());
            assertEquals(secondNote, expect(http, base, mgr, "GET", comments + "?page=1&size=1", null, 200)
                    .path("items").get(0));
            assertEquals("RESOLVED",expect(http,base,rep,"PUT",status,Map.of("status","RESOLVED","comment","Public resolution note"),200).path("status").asText());
            var stats=expect(http,base,mgr,"GET","/stats/dashboard",null,200);
            assertEquals(1,stats.path("totals").path("total").asInt());
            assertEquals(1,stats.path("byStatus").path("RESOLVED").asInt());
            assertEquals(1,stats.path("byCategory").path("POTHOLE").asInt());
            assertEquals(0,expect(http,base,mgr,"GET","/stats/dashboard?from=2000-01-01&to=2000-01-02",null,200).path("totals").path("total").asInt());
            UUID caseId=UUID.fromString(id);
            var resolution = JSON.readTree(db.queryForObject("""
                    SELECT body FROM workflow.event_outbox WHERE case_id=? AND routing_key='workflow.status.changed'
                    ORDER BY revision DESC LIMIT 1
                    """, String.class, caseId));
            assertEquals("Public resolution note",resolution.path("data").path("publicComment").asText());
            assertFalse(resolution.toString().contains("<b>Work done</b>"));
            assertEquals(1,countRoute(db,caseId,"workflow.validated"));
            assertEquals(2,countRoute(db,caseId,"workflow.assigned"));
            assertEquals(5,countRoute(db,caseId,"workflow.status.changed"));
            assertEquals(2,db.queryForObject("SELECT count(*) FROM workflow.review_history WHERE case_id=?",Integer.class,caseId));
            assertEquals("Priority override",db.queryForObject("SELECT reason FROM workflow.review_history WHERE case_id=? AND decision='APPROVE'",String.class,caseId));
            var validated=JSON.readTree(db.queryForObject("SELECT body FROM workflow.event_outbox WHERE case_id=? AND routing_key='workflow.validated'",String.class,caseId));
            assertEquals("P1",validated.path("data").path("priority").asText());
            assertTrue(validated.path("data").path("workflowRevision").asLong()>0);
            assertEquals(1,db.queryForObject("SELECT count(*) FROM workflow.assignments WHERE case_id=? AND ended_at IS NULL",Integer.class,caseId));

            UUID rejectedReport=UUID.randomUUID();
            lifecycle.applyEvent(UUID.randomUUID(),rejectedReport,REPORT_CREATED);
            lifecycle.applyEvent(UUID.randomUUID(),rejectedReport,ANALYSIS_FAILED);
            String rejectId=expect(http,base,mgr,"GET","/workflow/cases?reportId="+rejectedReport,null,200).path("id").asText();
            assertEquals("REJECTED",expect(http,base,mgr,"PUT","/workflow/cases/"+rejectId+"/validate",
                    Map.of("decision","REJECT","reason","Duplicate fixture"),200).path("status").asText());
            var rejection = JSON.readTree(db.queryForObject("""
                    SELECT body FROM workflow.event_outbox WHERE case_id=? AND routing_key='workflow.status.changed'
                    ORDER BY revision DESC LIMIT 1
                    """, String.class, UUID.fromString(rejectId)));
            assertFalse(rejection.path("data").has("publicComment"));
            expect(http,base,mgr,"POST","/workflow/cases/"+rejectId+"/assign",assignment,409);

            UUID manualReport = UUID.randomUUID();
            lifecycle.applyEvent(UUID.randomUUID(), manualReport, REPORT_CREATED);
            UUID manualId = UUID.fromString(expect(http, base, mgr, "GET",
                    "/workflow/cases?reportId=" + manualReport, null, 200).path("id").asText());
            String manualRoot = "/workflow/cases/" + manualId;
            String fallback = manualRoot + "/manual-review";
            expect(http, base, ag, "POST", fallback, null, 403);
            assertEquals("ANALYSIS_TIMEOUT_NOT_ELAPSED", expect(http, base, mgr, "POST", fallback, null, 409)
                    .path("code").asText());
            assertEquals(1, countRoute(db, manualId, "workflow.status.changed"));
            db.update("""
                    UPDATE workflow.status_history SET changed_at = now() - interval '2 hours'
                    WHERE case_id = ? AND trigger = 'REPORT_CREATED'
                    """, manualId);
            STAFF.put(manager, Map.of("id", manager, "enabled", false, "roles", List.of("MANAGER"),
                    "departmentId", department));
            expect(http, base, mgr, "POST", fallback, null, 403);
            staff(manager, "MANAGER", department);
            try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
                var one = pool.submit(() -> request(http, base, mgr, "POST", fallback, null));
                var two = pool.submit(() -> request(http, base, mgr, "POST", fallback, null));
                var responses = List.of(one.get(), two.get());
                assertEquals(List.of(200, 409), responses.stream().map(HttpResponse::statusCode).sorted().toList());
                var opened = JSON.readTree(responses.stream().filter(r -> r.statusCode() == 200).findFirst().orElseThrow().body());
                assertEquals("AWAITING_VALIDATION", opened.path("status").asText());
                assertFalse(opened.hasNonNull("analysis"));
                assertFalse(opened.hasNonNull("validatedBy"));
            }
            assertEquals(manager, db.queryForObject("""
                    SELECT requested_by FROM workflow.status_history
                    WHERE case_id = ? AND trigger = 'ANALYSIS_TIMED_OUT' AND actor_role = 'SYSTEM' AND revision = 2
                    """, UUID.class, manualId));
            assertEquals(2, countRoute(db, manualId, "workflow.status.changed"));
            expect(http, base, mgr, "POST", manualRoot + "/assign", assignment, 409);
            expect(http, base, mgr, "PUT", manualRoot + "/validate",
                    Map.of("decision", "APPROVE", "categoryCode", "INACTIVE", "severity", "LOW"), 400);
            var manualApproval = expect(http, base, mgr, "PUT", manualRoot + "/validate",
                    Map.of("decision", "APPROVE", "categoryCode", "POTHOLE", "severity", "LOW"), 200);
            assertEquals("P2", manualApproval.path("priority").asText());
            assertEquals(manager.toString(), manualApproval.path("validatedBy").asText());
            assertFalse(manualApproval.hasNonNull("analysis"));
            expect(http, base, mgr, "POST", manualRoot + "/assign", assignment, 201);
            expect(http, base, outsider, "POST", fallback, null, 403);
            expect(http, base, adm, "POST", fallback, null, 409);
            assertEquals(1, countRoute(db, manualId, "workflow.validated"));
            assertEquals(1, countRoute(db, manualId, "workflow.assigned"));

            UUID raceReport = UUID.randomUUID();
            lifecycle.applyEvent(UUID.randomUUID(), raceReport, REPORT_CREATED);
            UUID raceId = UUID.fromString(expect(http, base, mgr, "GET",
                    "/workflow/cases?reportId=" + raceReport, null, 200).path("id").asText());
            db.update("""
                    UPDATE workflow.status_history SET changed_at = now() - interval '2 hours'
                    WHERE case_id = ? AND trigger = 'REPORT_CREATED'
                    """, raceId);
            try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
                var requested = pool.submit(() -> request(http, base, adm, "POST",
                        "/workflow/cases/" + raceId + "/manual-review", null).statusCode());
                var outcome = pool.submit(() -> lifecycle.applyEvent(UUID.randomUUID(), raceReport, ANALYSIS_FAILED));
                int statusCode = requested.get();
                assertTrue(statusCode == 200 || statusCode == 409);
                assertEquals(statusCode == 200 ? WorkflowLifecycle.EventResult.IGNORED_AFTER_MANUAL_REVIEW
                        : WorkflowLifecycle.EventResult.APPLIED, outcome.get());
                assertEquals(statusCode == 200 ? admin : null, db.queryForObject(
                        "SELECT requested_by FROM workflow.status_history WHERE case_id = ? AND revision = 2",
                        UUID.class, raceId));
            }
            assertEquals(2, countRoute(db, raceId, "workflow.status.changed"));

            String deptPath = "/departments/" + department;
            var inactive = Map.of("name", "Roads renamed", "active", false);
            expect(http, base, mgr, "PUT", deptPath, inactive, 403);
            assertEquals("UNRESOLVED_ASSIGNMENTS", expect(http, base, adm, "PUT", deptPath, inactive, 409).path("code").asText());
            String candidates = deptPath + "/eligible-agents?size=1";
            expect(http, base, ag, "GET", candidates, null, 403);
            expect(http, base, outsider, "GET", candidates, null, 403);
            assertEquals(2, expect(http, base, mgr, "GET", candidates, null, 200).path("totalItems").asInt());
            String machine = guardToken(authWorkload, "staff-eligibility:write");
            String internal = "/internal/auth/eligibility/";
            var disableAgent = Map.of("staffId", agent, "current", eligibility(department, true),
                    "requested", eligibility(department, false));
            String blocker = internal + UUID.randomUUID();
            expect(http, base, adm, "PUT", blocker, disableAgent, 401);
            expect(http, base, guardToken(authWorkload, "staff-eligibility:wrong"), "PUT", blocker, disableAgent, 401);
            assertEquals("UNRESOLVED_ASSIGNMENTS", expect(http, base, machine, "PUT", blocker, disableAgent, 409).path("code").asText());
            expect(http, base, ag, "PUT", manualRoot + "/status", Map.of("status", "IN_PROGRESS"), 200);
            assertEquals("UNRESOLVED_ASSIGNMENTS", expect(http, base, machine, "PUT", blocker, disableAgent, 409).path("code").asText());
            expect(http, base, ag, "PUT", manualRoot + "/status", Map.of("status", "RESOLVED"), 200);

            String pending = internal + UUID.randomUUID();
            assertEquals("RESERVED", expect(http, base, machine, "PUT", pending, disableAgent, 200).path("state").asText());
            expect(http, base, machine, "PUT", pending, disableAgent, 200);
            assertEquals(1, expect(http, base, mgr, "GET", candidates, null, 200).path("totalItems").asInt());
            assertEquals("ELIGIBILITY_CHANGE_PENDING", expect(http, base, mgr, "POST",
                    "/workflow/cases/" + raceId + "/assign", assignment, 409).path("code").asText());
            assertEquals("ELIGIBILITY_CHANGE_PENDING", expect(http, base, adm, "PUT", deptPath, inactive, 409).path("code").asText());
            assertEquals("ELIGIBILITY_CHANGE_PENDING", expect(http, base, ag, "PUT", manualRoot + "/status",
                    Map.of("status", "IN_PROGRESS"), 409).path("code").asText());
            assertEquals("ELIGIBILITY_CHANGE_PENDING", expect(http, base, ag, "POST", manualRoot + "/comments",
                    Map.of("message", "Reserved agent cannot write"), 409).path("code").asText());
            expect(http, base, machine, "PUT", pending + "/outcome", Map.of("change", disableAgent, "outcome", "ABORTED"), 200);
            expect(http, base, machine, "PUT", pending + "/outcome", Map.of("change", disableAgent, "outcome", "ABORTED"), 200);
            assertEquals("ABORTED", expect(http, base, machine, "GET", pending, null, 200).path("state").asText());
            String delayed = internal + UUID.randomUUID();
            expect(http, base, machine, "PUT", delayed + "/outcome", Map.of("change", disableAgent, "outcome", "ABORTED"), 200);
            assertEquals("ABORTED", expect(http, base, machine, "PUT", delayed, disableAgent, 200).path("state").asText());

            String raceRoot = "/workflow/cases/" + raceId;
            expect(http, base, mgr, "PUT", raceRoot + "/validate",
                    Map.of("decision", "APPROVE", "categoryCode", "POTHOLE", "severity", "LOW"), 200);
            String eligibilityRace = internal + UUID.randomUUID();
            try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
                var reservation = pool.submit(() -> request(http, base, machine, "PUT", eligibilityRace, disableAgent).statusCode());
                var assigned = pool.submit(() -> request(http, base, mgr, "POST", raceRoot + "/assign", assignment).statusCode());
                int reserveStatus = reservation.get(), assignmentStatus = assigned.get();
                assertTrue(reserveStatus == 200 && assignmentStatus == 409 || reserveStatus == 409 && assignmentStatus == 201);
                if (assignmentStatus == 201) {
                    expect(http, base, ag, "PUT", raceRoot + "/status", Map.of("status", "IN_PROGRESS"), 200);
                    expect(http, base, ag, "PUT", raceRoot + "/status", Map.of("status", "RESOLVED"), 200);
                } else {
                    expect(http, base, machine, "PUT", eligibilityRace + "/outcome",
                            Map.of("change", disableAgent, "outcome", "COMMITTED"), 200);
                }
            }
            assertFalse(expect(http, base, adm, "PUT", deptPath, inactive, 200).path("active").asBoolean());
            expect(http, base, adm, "GET", candidates, null, 404);
            String badDepartment = internal + UUID.randomUUID();
            var enter = Map.of("staffId", agent, "current", eligibility(otherDepartment, true),
                    "requested", eligibility(department, true));
            assertEquals("DEPARTMENT_INACTIVE", expect(http, base, machine, "PUT", badDepartment, enter, 409).path("code").asText());
            assertTrue(expect(http, base, adm, "PUT", deptPath,
                    Map.of("name", "Roads renamed", "active", true), 200).path("active").asBoolean());
            assertEquals(3, db.queryForObject("SELECT count(*) FROM workflow.department_audit WHERE department_id=?", Integer.class, department));
            assertEquals(2, db.queryForObject("SELECT count(*) FROM workflow.assignments WHERE case_id=?", Integer.class, caseId));

            // A mutation that wins the lock must finish before a reservation can invalidate its live authorization.
            String managerReservation = internal + UUID.randomUUID();
            var disableManager = Map.of("staffId", manager,
                    "current", Map.of("role", "MANAGER", "enabled", true, "departmentId", department),
                    "requested", Map.of("role", "MANAGER", "enabled", false, "departmentId", department));
            var pause = new DirectoryPause(manager, new CountDownLatch(1), new CountDownLatch(1));
            directoryPause.set(pause);
            try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
                var mutation = pool.submit(() -> request(http, base, mgr, "POST", manualRoot + "/comments",
                        Map.of("message", "Authorized before reservation")));
                try {
                    assertTrue(pause.entered().await(4, TimeUnit.SECONDS));
                    var reservation = pool.submit(() -> request(http, base, machine, "PUT", managerReservation, disableManager));
                    assertTrue(awaitEligibilityWaiter(db), "Reservation must wait while live authorization is in flight");
                    pause.release().countDown();
                    assertEquals(201, mutation.get(8, TimeUnit.SECONDS).statusCode());
                    assertEquals(200, reservation.get(8, TimeUnit.SECONDS).statusCode());
                } finally {
                    pause.release().countDown();
                }
            }
            assertEquals("ELIGIBILITY_CHANGE_PENDING", expect(http, base, mgr, "POST", manualRoot + "/comments",
                    Map.of("message", "Reserved manager cannot write"), 409).path("code").asText());

            UUID reviewReport = UUID.randomUUID();
            lifecycle.applyEvent(UUID.randomUUID(), reviewReport, REPORT_CREATED);
            var reviewId = UUID.fromString(expect(http, base, adm, "GET", "/workflow/cases?reportId=" + reviewReport,
                    null, 200).path("id").asText());
            db.update("UPDATE workflow.status_history SET changed_at=now()-interval '2 hours' WHERE case_id=?", reviewId);
            var reviewRoot = "/workflow/cases/" + reviewId;
            assertEquals("ELIGIBILITY_CHANGE_PENDING", expect(http, base, mgr, "POST", reviewRoot + "/manual-review",
                    null, 409).path("code").asText());
            assertEquals(1, countRoute(db, reviewId, "workflow.status.changed"));
            expect(http, base, adm, "POST", reviewRoot + "/manual-review", null, 200);
            var validation = Map.of("decision", "APPROVE", "categoryCode", "POTHOLE", "severity", "LOW");
            assertEquals("ELIGIBILITY_CHANGE_PENDING", expect(http, base, mgr, "PUT", reviewRoot + "/validate",
                    validation, 409).path("code").asText());
            assertEquals(0, countRoute(db, reviewId, "workflow.validated"));
            assertEquals(1, db.queryForObject("SELECT count(*) FROM workflow.comments WHERE case_id=?", Integer.class, manualId));

            STAFF.put(manager, Map.of("id", manager, "enabled", false, "roles", List.of("MANAGER"), "departmentId", department));
            expect(http, base, machine, "PUT", managerReservation + "/outcome",
                    Map.of("change", disableManager, "outcome", "COMMITTED"), 200);
            expect(http, base, mgr, "PUT", reviewRoot + "/validate", validation, 403);
            expect(http, base, adm, "PUT", reviewRoot + "/validate", validation, 200);
        } finally { upstream.stop(0);STAFF.clear(); }
    }

    private record DirectoryPause(UUID staffId, CountDownLatch entered, CountDownLatch release) {}

    private static boolean awaitEligibilityWaiter(JdbcTemplate db) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
        do {
            if (Boolean.TRUE.equals(db.queryForObject("""
                    SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND NOT granted
                    AND database=(SELECT oid FROM pg_database WHERE datname=current_database()))
                    """, Boolean.class))) return true;
            Thread.sleep(20);
        } while (System.nanoTime() < deadline);
        return false;
    }
    private static Map<String, Object> eligibility(UUID department, boolean enabled) {
        return Map.of("role", "AGENT", "departmentId", department, "enabled", enabled);
    }
    private static String guardToken(RSAKey key, String scope) throws Exception {
        var now = Instant.now();
        var token = new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.getKeyID()).build(),
                new JWTClaimsSet.Builder().issuer("https://civicsignal.internal/auth").subject("auth-service")
                .audience("civicsignal-workflow-eligibility").claim("scope", scope).issueTime(Date.from(now))
                .expirationTime(Date.from(now.plusSeconds(60))).jwtID(UUID.randomUUID().toString()).build());
        token.sign(new RSASSASigner(key));
        return token.serialize();
    }
    private static void staff(UUID id,String role,UUID department) {
        STAFF.put(id,Map.of("id",id,"enabled",true,"roles",List.of(role),"departmentId",department));
    }
    private static int countRoute(JdbcTemplate db,UUID id,String route) {
        return db.queryForObject("SELECT count(*) FROM workflow.event_outbox WHERE case_id=? AND routing_key=?",Integer.class,id,route);
    }
    private static String token(RSAKey key,UUID id,String role) throws Exception {
        var now=Instant.now();var jwt=new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.getKeyID()).build(),
                new JWTClaimsSet.Builder().issuer("https://auth.example.test").subject(id.toString()).audience("test-workflow")
                .claim("roles",List.of(role)).issueTime(Date.from(now)).expirationTime(Date.from(now.plusSeconds(900)))
                .jwtID(UUID.randomUUID().toString()).build());
        jwt.sign(new RSASSASigner(key));return jwt.serialize();
    }
    private static void reply(com.sun.net.httpserver.HttpExchange e,int status,String body) throws java.io.IOException {
        byte[] bytes=body.getBytes(StandardCharsets.UTF_8);e.getResponseHeaders().set("Content-Type","application/json");
        e.sendResponseHeaders(status,bytes.length);try(var out=e.getResponseBody()){out.write(bytes);}
    }
    private static HttpResponse<String> request(HttpClient http,String base,String token,String method,String path,Object body) throws Exception {
        var b=HttpRequest.newBuilder(URI.create(base+path)).timeout(Duration.ofSeconds(10))
                .header("Authorization","Bearer "+token).header("Content-Type","application/json");
        b.method(method,body==null?HttpRequest.BodyPublishers.noBody():HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(body)));
        return http.send(b.build(),HttpResponse.BodyHandlers.ofString());
    }
    private static JsonNode expect(HttpClient http,String base,String token,String method,String path,Object body,int status) throws Exception {
        var got=request(http,base,token,method,path,body);assertEquals(status,got.statusCode(),got.body());return JSON.readTree(got.body());
    }
}
