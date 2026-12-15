package ma.civicsignal.notificationservice.messaging;
import java.util.UUID;
import ma.civicsignal.notificationservice.service.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
@Service
public class NotificationEffect {
 private final JdbcTemplate db;private final RecipientDirectory directory;private final NotificationStore store;
 public NotificationEffect(JdbcTemplate db,RecipientDirectory directory,NotificationStore store){this.db=db;this.directory=directory;this.store=store;}
 @Transactional public void apply(NotificationEvent e){
  if(db.update("INSERT INTO notification.processed_events(event_id) VALUES(?) ON CONFLICT DO NOTHING",e.id())==0)return;
  UUID user;String title,message;
  if(e.type().equals("ReportStatusChanged")){
   user=directory.owner(e.reportId());if(user==null)throw new IllegalStateException("Report owner unavailable");
   title="Mise à jour du signalement";message="Nouveau statut : "+switch(e.status()){case "SUBMITTED"->"Soumis";case "UNDER_ANALYSIS"->"En analyse";case "AWAITING_VALIDATION"->"À valider";case "ASSIGNED"->"Affecté";case "IN_PROGRESS"->"En cours";case "RESOLVED"->"Résolu";default->"Rejeté";};
  }else if(e.type().equals("ReportAssigned")){user=e.agentId();title="Nouvelle intervention";message="Un dossier vous a été affecté.";}
  else return; // Other events must not create duplicate citizen status notifications.
  var contact=directory.contact(user);if(contact==null)throw new IllegalStateException("Recipient unavailable");if(!contact.enabled())return;
  var p=store.preferences(user);
  if(p.inAppEnabled())insert(e,user,title,message,"IN_APP");
  if(p.emailEnabled()){var id=insert(e,user,title,message,"EMAIL");db.update("INSERT INTO notification.email_delivery(notification_id) VALUES(?)",id);}
 }
 private UUID insert(NotificationEvent e,UUID user,String title,String message,String channel){
  UUID id=UUID.randomUUID();db.update("INSERT INTO notification.notifications(id,event_id,recipient_id,report_id,type,title,message,channel) VALUES(?,?,?,?,?,?,?,?)",id,e.id(),user,e.reportId(),e.type(),title,message,channel);return id;
 }
}
