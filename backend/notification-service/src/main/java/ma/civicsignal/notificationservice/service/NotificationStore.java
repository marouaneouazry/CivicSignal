package ma.civicsignal.notificationservice.service;
import java.time.OffsetDateTime;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.web.server.ResponseStatusException;
@Service
public class NotificationStore {
 private final JdbcTemplate db;
 public NotificationStore(JdbcTemplate db){this.db=db;}
 public record Preferences(Boolean inAppEnabled,Boolean emailEnabled){}
 public record Notification(UUID id,UUID reportId,String type,String title,String message,String channel,boolean read,OffsetDateTime createdAt){}
 public record Page(List<Notification> items,int page,int size,long totalItems,long totalPages){}
 public record StreamRow(long sequence,Notification notification){}
 public Preferences preferences(UUID user){return db.query("SELECT in_app_enabled,email_enabled FROM notification.preferences WHERE recipient_id=?",(rs,n)->new Preferences(rs.getBoolean(1),rs.getBoolean(2)),user).stream().findFirst().orElse(new Preferences(true,false));}
 @Transactional public Preferences update(UUID user,Preferences p){
  if(p==null||p.inAppEnabled()==null||p.emailEnabled()==null)throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"Both preferences required");
  db.update("INSERT INTO notification.preferences VALUES(?,?,?) ON CONFLICT(recipient_id) DO UPDATE SET in_app_enabled=excluded.in_app_enabled,email_enabled=excluded.email_enabled",user,p.inAppEnabled(),p.emailEnabled());
  return p;
 }
 @Transactional(readOnly=true,isolation=Isolation.REPEATABLE_READ)
 public Page list(UUID user,int page,int size,Boolean read,String sort){
  if(page<0||size<1||size>100||!Set.of("createdAt,desc","createdAt,asc").contains(sort))throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"Invalid page or sort");
  String where=" FROM notification.notifications WHERE recipient_id=? AND channel='IN_APP'"+(read==null?"":" AND read=?");
  var args=new ArrayList<Object>();args.add(user);if(read!=null)args.add(read);
  long count=db.queryForObject("SELECT count(*)"+where,Long.class,args.toArray());args.add(size);args.add((long)page*size);
  var rows=db.query("SELECT *"+where+" ORDER BY sequence "+(sort.endsWith("asc")?"ASC":"DESC")+" LIMIT ? OFFSET ?",(rs,n)->row(rs),args.toArray());
  return new Page(rows,page,size,count,(count+size-1)/size);
 }
 @Transactional public void read(UUID user,UUID id){if(db.update("UPDATE notification.notifications SET read=true WHERE recipient_id=? AND id=? AND channel='IN_APP'",user,id)==0)throw new ResponseStatusException(HttpStatus.NOT_FOUND);}
 public long cursor(UUID user,String cursor){
  if(cursor==null||cursor.isBlank())return 0;
  try{UUID id=UUID.fromString(cursor);if(!id.toString().equalsIgnoreCase(cursor))throw new IllegalArgumentException();
   return db.queryForList("SELECT sequence FROM notification.notifications WHERE recipient_id=? AND id=? AND channel='IN_APP'",Long.class,user,id).stream().findFirst().orElseThrow(()->new ResponseStatusException(HttpStatus.CONFLICT,"Reload notification list"));
  }catch(IllegalArgumentException e){throw new ResponseStatusException(HttpStatus.CONFLICT,"Reload notification list");}
 }
 public List<StreamRow> after(UUID user,long cursor){
  return db.query("SELECT * FROM notification.notifications WHERE recipient_id=? AND channel='IN_APP' AND sequence>? ORDER BY sequence LIMIT 100",(rs,n)->new StreamRow(rs.getLong("sequence"),row(rs)),user,cursor);
 }
 private static Notification row(java.sql.ResultSet rs)throws java.sql.SQLException{return new Notification(rs.getObject("id",UUID.class),rs.getObject("report_id",UUID.class),rs.getString("type"),rs.getString("title"),rs.getString("message"),rs.getString("channel"),rs.getBoolean("read"),rs.getObject("created_at",OffsetDateTime.class));}
}
