package ma.civicsignal.reportservice.controller;
import java.util.UUID;
import ma.civicsignal.reportservice.repository.ReportRepository;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.*;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
@RestController
@ConditionalOnProperty(name="civicsignal.notification-directory.enabled",havingValue="true")
public class NotificationDirectoryController {
 private final ReportRepository reports;
 public NotificationDirectoryController(ReportRepository reports) { this.reports=reports; }
 public record Recipient(UUID reportId, UUID userId) {}
 @Transactional(readOnly=true)
 @GetMapping("/internal/notification/recipient/{id}")
 public ResponseEntity<Recipient> lookup(@PathVariable UUID id) {
  var entity=reports.findById(id).orElseThrow(()->new ResponseStatusException(HttpStatus.NOT_FOUND));
  return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(new Recipient(entity.getId(),entity.getOwnerId()));
 }
}
