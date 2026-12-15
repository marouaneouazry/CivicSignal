package ma.civicsignal.authservice.controller;

import java.util.List;
import java.util.UUID;
import ma.civicsignal.authservice.repository.AccountRepository;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.http.HttpStatus;

@RestController
@ConditionalOnProperty(name = "civicsignal.workflow-directory.enabled", havingValue = "true")
public class WorkflowDirectoryController {
    private final AccountRepository accounts;
    public WorkflowDirectoryController(AccountRepository accounts) { this.accounts = accounts; }
    public record Staff(UUID id, boolean enabled, List<String> roles, UUID departmentId) {}

    @Transactional(readOnly = true)
    @GetMapping("/internal/workflow/staff/{id}")
    public ResponseEntity<Staff> staff(@PathVariable UUID id) {
        var account = accounts.findById(id).orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        var roles = account.getRoles().stream().map(role -> role.getName().name()).sorted().toList();
        if (roles.stream().noneMatch(role -> List.of("MANAGER", "ADMIN", "AGENT").contains(role)))
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(new Staff(account.getId(), account.isEnabled(), roles, account.getDepartmentId()));
    }
}
