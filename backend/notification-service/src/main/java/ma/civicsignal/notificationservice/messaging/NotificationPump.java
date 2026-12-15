package ma.civicsignal.notificationservice.messaging;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;
import org.springframework.scheduling.annotation.Scheduled;
@Component
@ConditionalOnProperty(name="civicsignal.messaging.enabled",havingValue="true")
public class NotificationPump {
 private final NotificationConsumer consumer;
 public NotificationPump(NotificationConsumer consumer){this.consumer=consumer;}
 @Scheduled(fixedDelayString="${civicsignal.messaging.poll-ms:2000}") void poll(){try{for(int i=0;i<20&&consumer.pollOne();i++){} }catch(RuntimeException e){org.slf4j.LoggerFactory.getLogger(getClass()).warn("Notification consumer unavailable; delivery retained");}}
}
