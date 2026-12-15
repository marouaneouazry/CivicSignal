package ma.civicsignal.notificationservice;
import static org.junit.jupiter.api.Assertions.*;
import com.nimbusds.jose.*;
import com.nimbusds.jose.crypto.*;
import com.nimbusds.jose.jwk.*;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import com.nimbusds.jwt.*;
import com.rabbitmq.client.*;
import com.sun.net.httpserver.HttpServer;
import java.io.*;
import java.net.*;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import ma.civicsignal.notificationservice.messaging.*;
import ma.civicsignal.notificationservice.service.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.containers.wait.strategy.Wait;
import org.testcontainers.junit.jupiter.*;
import org.testcontainers.postgresql.PostgreSQLContainer;
import org.testcontainers.utility.DockerImageName;
import tools.jackson.databind.json.JsonMapper;
@Testcontainers
class NotificationIntegrationTest {
 static final String PASS=UUID.randomUUID().toString();
 @Container static final PostgreSQLContainer PG=new PostgreSQLContainer("postgres:17.12").withDatabaseName("notification_db").withUsername("notify_test").withPassword(PASS);
 @Container static final GenericContainer<?> RABBIT=new GenericContainer<>(DockerImageName.parse("rabbitmq:4.2.9-management@sha256:ccc474914a27f60b402c0945847b4b95987968525bc608a25f91b4baab299055")).withEnv("RABBITMQ_DEFAULT_USER","notify_test").withEnv("RABBITMQ_DEFAULT_PASS",PASS).withExposedPorts(5672).waitingFor(Wait.forListeningPort());
 @Test void replayIsolationPreferencesSseAndSmtp(@TempDir Path tmp)throws Exception{
  UUID owner=UUID.randomUUID(),other=UUID.randomUUID(),report=UUID.randomUUID(),event=UUID.randomUUID();
  var key=new RSAKeyGenerator(2048).keyID("user").generate();var workload=new RSAKeyGenerator(2048).keyID("notify").generate();
  var file=Files.writeString(tmp.resolve("private.json"),workload.toJSONString());
  var server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
  server.createContext("/jwks",e->reply(e,200,new JWKSet(key.toPublicJWK()).toString()));
  server.createContext("/internal/notification/recipient/",e->{try{verify(e,workload,"civicsignal-report-notification","recipient:read");reply(e,200,"{\"reportId\":\""+report+"\",\"userId\":\""+owner+"\"}");}catch(Exception|AssertionError ex){reply(e,403,"{}");}});
  server.createContext("/internal/notification/contact/",e->{try{verify(e,workload,"civicsignal-auth-notification","contact:read");String id=e.getRequestURI().getPath().substring("/internal/notification/contact/".length());reply(e,200,"{\"id\":\""+id+"\",\"enabled\":true,\"email\":\"test@example.test\"}");}catch(Exception|AssertionError ex){reply(e,403,"{}");}});
  server.start();String upstream="http://127.0.0.1:"+server.getAddress().getPort();
  try(var app=new SpringApplicationBuilder(NotificationServiceApplication.class).run(
   "--spring.config.location=classpath:/application.yml","--spring.config.import=","--spring.datasource.url="+PG.getJdbcUrl(),"--spring.datasource.username="+PG.getUsername(),"--spring.datasource.password="+PASS,
   "--RABBITMQ_HOST="+RABBIT.getHost(),"--RABBITMQ_PORT="+RABBIT.getMappedPort(5672),"--RABBITMQ_USER=notify_test","--RABBITMQ_PASSWORD="+PASS,
   "--AUTH_JWKS_URI="+upstream+"/jwks","--AUTH_JWT_ISSUER=https://auth.example.test","--AUTH_JWT_AUDIENCE=notify-test","--NOTIFICATION_AUTH_URL="+upstream,"--NOTIFICATION_REPORT_URL="+upstream,"--NOTIFICATION_DIRECTORY_PRIVATE_JWK_FILE="+file,
   "--server.port=0","--eureka.client.enabled=false","--spring.cloud.discovery.enabled=false");
   var conn=app.getBean(Broker.class).connect();var channel=conn.createChannel();var http=HttpClient.newHttpClient()){
   channel.exchangeDeclare("civicsignal.events","topic",true);channel.queueDeclare("civicsignal.notification.events",true,false,false,Map.of("x-queue-type","quorum"));channel.queueBind("civicsignal.notification.events","civicsignal.events","workflow.status.changed");
   String base="http://127.0.0.1:"+((WebServerApplicationContext)app).getWebServer().getPort();
   String token=token(key,owner),outsider=token(key,other);var json=app.getBean(JsonMapper.class);var db=app.getBean(JdbcTemplate.class);
   assertEquals(200,request(http,base,token,"PUT","/notifications/preferences","{\"inAppEnabled\":true,\"emailEnabled\":true}").statusCode());
   byte[] body=json.writeValueAsBytes(Map.of("eventId",event,"eventType","ReportStatusChanged","schemaVersion",1,"occurredAt",Instant.now().toString(),"producer","workflow-service","correlationId",report,"data",Map.of("reportId",report,"oldStatus","ASSIGNED","newStatus","IN_PROGRESS","workflowRevision",1)));
   var broker=app.getBean(Broker.class);var consumer=app.getBean(NotificationConsumer.class);
   for(int i=0;i<2;i++){broker.publish(conn,"civicsignal.events","workflow.status.changed",event.toString(),body,1);assertTrue(consumer.pollOne());}
   assertEquals(2,db.queryForObject("SELECT count(*) FROM notification.notifications",Integer.class));
   assertEquals(1,db.queryForObject("SELECT count(*) FROM notification.processed_events",Integer.class));
   var page=json.readTree(request(http,base,token,"GET","/notifications",null).body());assertEquals(1,page.path("totalItems").asInt());
   String id=page.path("items").get(0).path("id").asText();
   assertEquals(0,json.readTree(request(http,base,outsider,"GET","/notifications",null).body()).path("totalItems").asInt());
   assertEquals(404,request(http,base,outsider,"PUT","/notifications/"+id+"/read",null).statusCode());
   assertEquals(204,request(http,base,token,"PUT","/notifications/"+id+"/read",null).statusCode());
   assertEquals(0,json.readTree(request(http,base,token,"GET","/notifications?read=false",null).body()).path("totalItems").asInt());
   assertEquals(401,request(http,base,null,"GET","/notifications",null).statusCode());
   var store=app.getBean(NotificationStore.class);
   assertEquals(1,store.after(owner,0).size());assertEquals(0,store.after(owner,store.cursor(owner,id)).size());assertEquals(0,store.after(other,0).size());
   assertThrows(org.springframework.web.server.ResponseStatusException.class,()->store.cursor(other,id));
   var foreign=http.send(HttpRequest.newBuilder(URI.create(base+"/notifications/stream")).header("Authorization","Bearer "+outsider).header("Last-Event-ID",id).GET().build(),HttpResponse.BodyHandlers.ofString());assertEquals(409,foreign.statusCode());
   try(var pool=Executors.newVirtualThreadPerTaskExecutor()){
    var replay=pool.submit(()->{var response=http.send(HttpRequest.newBuilder(URI.create(base+"/notifications/stream")).header("Authorization","Bearer "+token).GET().build(),HttpResponse.BodyHandlers.ofInputStream());assertEquals(200,response.statusCode());
      try(var reader=new BufferedReader(new InputStreamReader(response.body(),StandardCharsets.UTF_8))){String line;while((line=reader.readLine())!=null){if(line.equals("id:"+id)||line.equals("id: "+id))return true;}return false;}});
    assertTrue(replay.get(15,TimeUnit.SECONDS));
   }
   try(var smtp=new TestSmtp()){
    var sender=new EmailDelivery(db,app.getBean(RecipientDirectory.class),store,"127.0.0.1",smtp.port(),"test@example.test","","",false);
    assertTrue(sender.dispatchOne());assertFalse(sender.dispatchOne());assertEquals(1,smtp.messages.get());
    assertEquals("SENT",db.queryForObject("SELECT state FROM notification.email_delivery",String.class));
   }
  }finally{server.stop(0);}
 }
 static void verify(com.sun.net.httpserver.HttpExchange e,RSAKey key,String audience,String scope)throws Exception{
  var jwt=SignedJWT.parse(e.getRequestHeaders().getFirst("Authorization").substring(7));assertTrue(jwt.verify(new RSASSAVerifier(key.toPublicJWK())));assertEquals(List.of(audience),jwt.getJWTClaimsSet().getAudience());assertEquals(scope,jwt.getJWTClaimsSet().getStringClaim("scope"));
 }
 static void reply(com.sun.net.httpserver.HttpExchange e,int status,String s)throws IOException{byte[] body=s.getBytes(StandardCharsets.UTF_8);e.getResponseHeaders().set("Content-Type","application/json");e.sendResponseHeaders(status,body.length);try(var out=e.getResponseBody()){out.write(body);} }
 static String token(RSAKey key,UUID id)throws Exception{var now=Instant.now();var jwt=new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.getKeyID()).build(),new JWTClaimsSet.Builder().issuer("https://auth.example.test").audience("notify-test").subject(id.toString()).issueTime(Date.from(now)).expirationTime(Date.from(now.plusSeconds(600))).claim("roles",List.of("CITIZEN")).build());jwt.sign(new RSASSASigner(key));return jwt.serialize();}
 static HttpResponse<String> request(HttpClient http,String base,String token,String method,String path,String body)throws Exception{var r=HttpRequest.newBuilder(URI.create(base+path)).timeout(java.time.Duration.ofSeconds(10));if(token!=null)r.header("Authorization","Bearer "+token);if(body!=null)r.header("Content-Type","application/json");return http.send(r.method(method,body==null?HttpRequest.BodyPublishers.noBody():HttpRequest.BodyPublishers.ofString(body)).build(),HttpResponse.BodyHandlers.ofString());}
 static class TestSmtp implements AutoCloseable{
  final ServerSocket server=new ServerSocket(0,1,InetAddress.getLoopbackAddress());final AtomicInteger messages=new AtomicInteger();final Thread thread;
  TestSmtp()throws IOException{thread=Thread.startVirtualThread(()->{try(var socket=server.accept();var in=new BufferedReader(new InputStreamReader(socket.getInputStream(),StandardCharsets.US_ASCII));var out=new PrintWriter(socket.getOutputStream(),true,StandardCharsets.US_ASCII)){out.print("220 test SMTP\r\n");out.flush();String line;boolean data=false;while((line=in.readLine())!=null){String response="250 OK";if(data){if(!line.equals("."))continue;data=false;messages.incrementAndGet();}else if(line.equalsIgnoreCase("DATA")){response="354 End data";data=true;}else if(line.startsWith("QUIT")){out.print("221 Bye\r\n");out.flush();break;}out.print(response+"\r\n");out.flush();}}catch(IOException ignored){}});}
  int port(){return server.getLocalPort();}public void close()throws Exception{server.close();thread.join(2000);}
 }
}
