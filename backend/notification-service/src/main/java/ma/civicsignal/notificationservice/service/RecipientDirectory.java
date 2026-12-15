package ma.civicsignal.notificationservice.service;
import com.nimbusds.jose.*;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jwt.*;
import java.net.URI;
import java.net.http.*;
import java.nio.file.*;
import java.time.*;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import tools.jackson.databind.json.JsonMapper;
@Component
public class RecipientDirectory {
 private final String auth,report,keyFile;private final JsonMapper json;
 private final HttpClient http=HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build();
 public record Contact(UUID id,boolean enabled,String email) {}
 public record Recipient(UUID reportId,UUID userId) {}
 public RecipientDirectory(JsonMapper json,@Value("${NOTIFICATION_AUTH_URL:http://127.0.0.1:8081}") String auth,@Value("${NOTIFICATION_REPORT_URL:http://127.0.0.1:8082}") String report,@Value("${NOTIFICATION_DIRECTORY_PRIVATE_JWK_FILE:}") String keyFile){this.json=json;this.auth=auth;this.report=report;this.keyFile=keyFile;}
 public UUID owner(UUID reportId){var r=lookup(report+"/internal/notification/recipient/"+reportId,"civicsignal-report-notification","recipient:read",Recipient.class);if(r==null)return null;if(!reportId.equals(r.reportId())||r.userId()==null)throw new IllegalStateException("Invalid recipient lookup");return r.userId();}
 public Contact contact(UUID id){var c=lookup(auth+"/internal/notification/contact/"+id,"civicsignal-auth-notification","contact:read",Contact.class);if(c!=null&&!id.equals(c.id()))throw new IllegalStateException("Invalid contact lookup");return c;}
 private <T>T lookup(String url,String audience,String scope,Class<T> type){
  try{var key=RSAKey.parse(Files.readString(Path.of(keyFile)));if(!key.isPrivate()||key.getKeyID()==null||key.size()<2048)throw new IllegalStateException();
   var now=Instant.now();var claims=new JWTClaimsSet.Builder().issuer("https://civicsignal.internal/notification").subject("notification-service").audience(audience).claim("scope",scope).issueTime(Date.from(now)).expirationTime(Date.from(now.plusSeconds(60))).jwtID(UUID.randomUUID().toString()).build();
   var token=new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.getKeyID()).build(),claims);token.sign(new RSASSASigner(key));
   var res=http.send(HttpRequest.newBuilder(URI.create(url)).timeout(Duration.ofSeconds(5)).header("Authorization","Bearer "+token.serialize()).GET().build(),HttpResponse.BodyHandlers.ofString());
   if(res.statusCode()==404)return null;if(res.statusCode()!=200)throw new IllegalStateException();return json.readValue(res.body(),type);
  }catch(InterruptedException e){Thread.currentThread().interrupt();throw new IllegalStateException("Directory unavailable");}catch(Exception e){throw new IllegalStateException("Directory unavailable");}
 }
}
