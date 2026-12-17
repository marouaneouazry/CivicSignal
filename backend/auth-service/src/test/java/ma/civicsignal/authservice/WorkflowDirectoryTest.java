package ma.civicsignal.authservice;

import static org.junit.jupiter.api.Assertions.*;
import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.Date;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import tools.jackson.databind.json.JsonMapper;

@Testcontainers
class WorkflowDirectoryTest {
    @Container
    static final PostgreSQLContainer POSTGRES = new PostgreSQLContainer("postgres:17.12")
            .withDatabaseName("auth_db").withUsername("auth_test").withPassword(UUID.randomUUID().toString());
    @Test
    void onlyDedicatedScopedWorkloadCanReadMinimalStaffRecord(@TempDir Path keys) throws Exception {
        var authKey = AuthTestSupport.createSigningKey(keys);
        var workload = new RSAKeyGenerator(2048).keyID("workflow-test").generate();
        var other = new RSAKeyGenerator(2048).keyID("workflow-test").generate();
        var publicJwk = Files.writeString(keys.resolve("workflow-public.json"), workload.toPublicJWK().toJSONString());
        try (var app = new SpringApplicationBuilder(AuthServiceApplication.class).run(
                "--spring.datasource.url="+POSTGRES.getJdbcUrl(),"--spring.datasource.username="+POSTGRES.getUsername(),
                "--spring.datasource.password="+POSTGRES.getPassword(),"--civicsignal.auth.private-key="+authKey.location().toUri(),
                "--civicsignal.auth.issuer=https://auth.example.test","--civicsignal.auth.audience=test-civicsignal-api",
                "--civicsignal.auth.allowed-origins=https://portal.example.test","--WORKFLOW_DIRECTORY_ENABLED=true",
                "--WORKFLOW_DIRECTORY_PUBLIC_JWK_FILE="+publicJwk,"--server.port=0","--eureka.client.enabled=false","--spring.cloud.discovery.enabled=false");
             var http = HttpClient.newHttpClient()) {
            var db = app.getBean(JdbcTemplate.class);
            UUID agent=UUID.randomUUID(), department=UUID.randomUUID(), citizen=UUID.randomUUID();
            String hash=app.getBean(PasswordEncoder.class).encode(UUID.randomUUID().toString());
            for (UUID id : new UUID[]{agent,citizen}) {
                db.update("INSERT INTO users(id,email,password_hash,first_name,last_name,department_id) VALUES (?,?,?,?,?,?)",
                        id,id+"@example.test",hash,"Synthetic","User",department);
                db.update("INSERT INTO user_roles(user_id,role_id) SELECT ?,id FROM roles WHERE name=?",id,id.equals(agent)?"AGENT":"CITIZEN");
            }
            String base="http://127.0.0.1:"+((WebServerApplicationContext)app).getWebServer().getPort()+"/internal/workflow/staff/";
            var valid = token(workload,"civicsignal-auth-directory","staff:read",60);
            var response = get(http,base+agent,valid);
            assertEquals(200,response.statusCode(),response.body());
            var body=JsonMapper.builder().build().readTree(response.body());
            assertEquals(agent.toString(),body.path("id").asText());
            assertEquals(department.toString(),body.path("departmentId").asText());
            assertEquals("AGENT",body.path("roles").get(0).asText());
            assertFalse(body.has("email")); assertFalse(body.has("passwordHash")); assertEquals(4,body.size());
            assertEquals(404,get(http,base+citizen,valid).statusCode());
            assertEquals(401,get(http,base+agent,null).statusCode());
            assertEquals(401,get(http,base+agent,token(other,"civicsignal-auth-directory","staff:read",60)).statusCode());
            assertEquals(401,get(http,base+agent,token(workload,"wrong-audience","staff:read",60)).statusCode());
            assertEquals(401,get(http,base+agent,token(workload,"civicsignal-auth-directory","wrong:scope",60)).statusCode());
            assertEquals(401,get(http,base+agent,token(workload,"civicsignal-auth-directory","staff:read",600)).statusCode());
            var query = Map.of("departmentId", department, "page", 0, "size", 1, "excluded", List.of());
            var candidates = agents(http, base, valid, query);
            assertEquals(200, candidates.statusCode(), candidates.body());
            var page = JsonMapper.builder().build().readTree(candidates.body());
            assertEquals(1, page.path("totalItems").asInt());
            assertEquals(agent.toString(), page.path("items").get(0).path("id").asText());
            assertEquals(3, page.path("items").get(0).size());
            var excluded = agents(http, base, valid, Map.of("departmentId", department, "page", 0, "size", 1,
                    "excluded", List.of(agent)));
            assertEquals(200, excluded.statusCode(), excluded.body());
            assertEquals(0, JsonMapper.builder().build().readTree(excluded.body()).path("totalItems").asInt());
            assertEquals(401, agents(http, base, token(other,"civicsignal-auth-directory","staff:read",60),
                    query).statusCode());
            db.update("UPDATE users SET enabled=false WHERE id=?",agent);
            assertFalse(JsonMapper.builder().build().readTree(get(http,base+agent,valid).body()).path("enabled").asBoolean());
            assertEquals(0, JsonMapper.builder().build().readTree(agents(http, base, valid, query).body()).path("totalItems").asInt());
        }
    }
    private static HttpResponse<String> agents(HttpClient http, String base, String token, Map<String, ?> body) throws Exception {
        var request = HttpRequest.newBuilder(URI.create(base + "eligible-agents")).header("Authorization", "Bearer " + token)
                .header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString(
                        JsonMapper.builder().build().writeValueAsString(body))).build();
        return http.send(request, HttpResponse.BodyHandlers.ofString());
    }
    private static String token(RSAKey key,String audience,String scope,int seconds) throws Exception {
        var now=Instant.now();
        var jwt=new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.getKeyID()).build(),
                new JWTClaimsSet.Builder().issuer("https://civicsignal.internal/workflow").subject("workflow-service")
                .audience(audience).claim("scope",scope).issueTime(Date.from(now)).expirationTime(Date.from(now.plusSeconds(seconds)))
                .jwtID(UUID.randomUUID().toString()).build());
        jwt.sign(new RSASSASigner(key)); return jwt.serialize();
    }
    private static HttpResponse<String> get(HttpClient http,String path,String token) throws Exception {
        var request=HttpRequest.newBuilder(URI.create(path));
        if(token!=null) request.header("Authorization","Bearer "+token);
        return http.send(request.GET().build(),HttpResponse.BodyHandlers.ofString());
    }
}
