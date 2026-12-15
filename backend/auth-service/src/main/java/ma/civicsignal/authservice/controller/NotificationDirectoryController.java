package ma.civicsignal.authservice.controller;
import java.util.UUID;
import ma.civicsignal.authservice.repository.AccountRepository;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.*;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
@RestController
@ConditionalOnProperty(name="civicsignal.notification-directory.enabled",havingValue="true")
public class NotificationDirectoryController {
 private final AccountRepository accounts;
 public NotificationDirectoryController(AccountRepository accounts) { this.accounts=accounts; }
 public record Contact(UUID id, boolean enabled, String email) {}
 @Transactional(readOnly=true)
 @GetMapping("/internal/notification/contact/{id}")
 public ResponseEntity<Contact> lookup(@PathVariable UUID id) {
  var entity=accounts.findById(id).orElseThrow(()->new ResponseStatusException(HttpStatus.NOT_FOUND));
  return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(new Contact(entity.getId(),entity.isEnabled(),entity.isEnabled()?entity.getEmail():null));
 }
}
