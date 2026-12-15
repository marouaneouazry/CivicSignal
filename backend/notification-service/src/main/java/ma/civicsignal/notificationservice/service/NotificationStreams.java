package ma.civicsignal.notificationservice.service;
import java.time.Instant;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.http.HttpStatus;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
@Component
public class NotificationStreams {
 private final NotificationStore store;
 private final ConcurrentHashMap<UUID,Subscriber> streams=new ConcurrentHashMap<>();
 private static final class Subscriber {
  final UUID user;final Instant expiry;final SseEmitter emitter;long cursor;long heartbeat;
  Subscriber(UUID user,Instant expiry,SseEmitter emitter,long cursor){this.user=user;this.expiry=expiry;this.emitter=emitter;this.cursor=cursor;}
 }
 public NotificationStreams(NotificationStore store){this.store=store;}
 public synchronized SseEmitter open(UUID user,Instant expiry,String last){
  long cursor=store.cursor(user,last);long timeout=expiry.toEpochMilli()-System.currentTimeMillis();
  if(timeout<=0)throw new ResponseStatusException(HttpStatus.UNAUTHORIZED);
  if(streams.size()>=200||streams.values().stream().filter(s->s.user.equals(user)).count()>=5)throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS);
  var id=UUID.randomUUID();var emitter=new SseEmitter(Math.min(timeout,900000L));var sub=new Subscriber(user,expiry,emitter,cursor);streams.put(id,sub);
  emitter.onCompletion(()->streams.remove(id));emitter.onTimeout(()->{streams.remove(id);emitter.complete();});emitter.onError(e->streams.remove(id));
  return emitter;
 }
 @Scheduled(fixedDelayString="${civicsignal.notification.stream-poll-ms:1000}")
 void poll(){
  streams.forEach((id,s)->{try{
   if(!s.expiry.isAfter(Instant.now())){streams.remove(id);s.emitter.complete();return;}
   for(var row:store.after(s.user,s.cursor)){
    if(!s.expiry.isAfter(Instant.now())){streams.remove(id);s.emitter.complete();return;}
    var n=row.notification();s.emitter.send(SseEmitter.event().id(n.id().toString()).name("notification.created").data(n,org.springframework.http.MediaType.APPLICATION_JSON));s.cursor=row.sequence();
   }
   if(System.currentTimeMillis()-s.heartbeat>=15000){s.emitter.send(SseEmitter.event().comment("heartbeat"));s.heartbeat=System.currentTimeMillis();}
  }catch(Exception e){streams.remove(id);s.emitter.complete();}});
 }
}
