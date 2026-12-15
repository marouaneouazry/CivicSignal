package ma.civicsignal.notificationservice.controller;
import java.util.UUID;
import ma.civicsignal.notificationservice.service.*;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
@RestController
@RequestMapping("/notifications")
public class NotificationController {
 private final NotificationStore store;private final NotificationStreams streams;
 public NotificationController(NotificationStore store,NotificationStreams streams){this.store=store;this.streams=streams;}
 private UUID id(Jwt jwt){return UUID.fromString(jwt.getSubject());}
 @GetMapping public ResponseEntity<NotificationStore.Page> list(@AuthenticationPrincipal Jwt jwt,@RequestParam(defaultValue="0") int page,@RequestParam(defaultValue="20") int size,@RequestParam(required=false) Boolean read,@RequestParam(defaultValue="createdAt,desc") String sort){return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(store.list(id(jwt),page,size,read,sort));}
 @PutMapping("/{id}/read") public ResponseEntity<Void> read(@AuthenticationPrincipal Jwt jwt,@PathVariable UUID id){store.read(id(jwt),id);return ResponseEntity.noContent().cacheControl(CacheControl.noStore()).build();}
 @GetMapping("/preferences") public ResponseEntity<NotificationStore.Preferences> preferences(@AuthenticationPrincipal Jwt jwt){return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(store.preferences(id(jwt)));}
 @PutMapping("/preferences") public ResponseEntity<NotificationStore.Preferences> preferences(@AuthenticationPrincipal Jwt jwt,@RequestBody NotificationStore.Preferences p){return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(store.update(id(jwt),p));}
 @GetMapping(value="/stream",produces=MediaType.TEXT_EVENT_STREAM_VALUE) public ResponseEntity<SseEmitter> stream(@AuthenticationPrincipal Jwt jwt,@RequestHeader(value="Last-Event-ID",required=false) String last){return ResponseEntity.ok().cacheControl(CacheControl.noStore()).header("X-Accel-Buffering","no").body(streams.open(id(jwt),jwt.getExpiresAt(),last));}
}
