package ma.civicsignal.notificationservice.service;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.mail.SimpleMailMessage;
import org.springframework.mail.javamail.JavaMailSenderImpl;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
@Component
@ConditionalOnProperty(name="civicsignal.email.enabled",havingValue="true")
public class EmailDelivery {
 private final JdbcTemplate db;private final RecipientDirectory directory;private final NotificationStore store;private final JavaMailSenderImpl mail;private final String from;
 public EmailDelivery(JdbcTemplate db,RecipientDirectory directory,NotificationStore store,
 @Value("${SMTP_HOST:127.0.0.1}") String host,@Value("${SMTP_PORT:1025}") int port,@Value("${SMTP_FROM:no-reply@example.test}") String from,
 @Value("${SMTP_USERNAME:}") String username,@Value("${SMTP_PASSWORD:}") String password,@Value("${SMTP_STARTTLS_REQUIRED:false}") boolean tls){
  this.db=db;this.directory=directory;this.store=store;this.from=from;mail=new JavaMailSenderImpl();mail.setHost(host);mail.setPort(port);
  if(!username.isBlank()){mail.setUsername(username);mail.setPassword(password);mail.getJavaMailProperties().put("mail.smtp.auth","true");}
  var p=mail.getJavaMailProperties();p.put("mail.smtp.starttls.enable",String.valueOf(tls));p.put("mail.smtp.starttls.required",String.valueOf(tls));p.put("mail.smtp.connectiontimeout","5000");p.put("mail.smtp.timeout","5000");p.put("mail.smtp.writetimeout","5000");
 }
 private record Delivery(UUID id,UUID user,String title,String message,int attempts){}
 @Scheduled(fixedDelayString="${civicsignal.email.poll-ms:3000}") public void poll(){try{for(int i=0;i<20&&dispatchOne();i++){} }catch(RuntimeException e){org.slf4j.LoggerFactory.getLogger(getClass()).warn("Notification email dispatch unavailable");}}
 public boolean dispatchOne(){
  // A crashed SMTP send cannot be retried safely; flag for manual reconciliation.
  db.update("UPDATE notification.email_delivery SET state='AMBIGUOUS',updated_at=now() WHERE state='SENDING' AND updated_at<now()-interval '5 minutes'");
  var pending=db.query("""
   WITH next AS (SELECT notification_id FROM notification.email_delivery WHERE state='PENDING' AND next_at<=now() ORDER BY next_at,notification_id LIMIT 1 FOR UPDATE SKIP LOCKED),
   claimed AS (UPDATE notification.email_delivery e SET state='SENDING',attempts=attempts+1,updated_at=now() FROM next WHERE e.notification_id=next.notification_id RETURNING e.notification_id,e.attempts)
   SELECT n.id,n.recipient_id,n.title,n.message,c.attempts FROM claimed c JOIN notification.notifications n ON n.id=c.notification_id
   """,(rs,n)->new Delivery(rs.getObject(1,UUID.class),rs.getObject(2,UUID.class),rs.getString(3),rs.getString(4),rs.getInt(5)));
  if(pending.isEmpty())return false;var d=pending.getFirst();
  RecipientDirectory.Contact contact;
  try{if(!store.preferences(d.user()).emailEnabled()){finish(d,"CANCELLED");return true;}contact=directory.contact(d.user());}
  catch(RuntimeException e){retry(d);return true;}
  if(contact==null||!contact.enabled()||contact.email()==null){finish(d,"CANCELLED");return true;}
  try{var msg=new SimpleMailMessage();msg.setFrom(from);msg.setTo(contact.email());msg.setSubject(d.title());msg.setText(d.message());mail.send(msg);finish(d,"SENT");}
  catch(org.springframework.mail.MailAuthenticationException e){finish(d,"DEAD");}
  catch(RuntimeException e){if(connectionFailure(e))retry(d);else finish(d,"AMBIGUOUS");}
  return true;
 }
 private boolean connectionFailure(Throwable t){for(int i=0;t!=null&&i<20;i++,t=t.getCause())if(t instanceof java.net.ConnectException||t instanceof java.net.UnknownHostException)return true;return false;}
 private void retry(Delivery d){db.update("UPDATE notification.email_delivery SET state=?,next_at=now()+ (? * interval '1 second'),updated_at=now() WHERE notification_id=? AND state='SENDING'",d.attempts()>=3?"DEAD":"PENDING",d.attempts()*30,d.id());}
 private void finish(Delivery d,String state){db.update("UPDATE notification.email_delivery SET state=?,updated_at=now() WHERE notification_id=? AND state='SENDING'",state,d.id());}
}
