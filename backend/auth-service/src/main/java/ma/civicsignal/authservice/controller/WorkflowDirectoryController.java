package ma.civicsignal.authservice.controller;

import java.util.List;
import java.util.UUID;
import java.util.stream.Collectors;
import ma.civicsignal.authservice.dto.StaffDirectory.Page;
import ma.civicsignal.authservice.repository.AccountRepository;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.annotation.Isolation;

@RestController
@ConditionalOnProperty(name = "civicsignal.workflow-directory.enabled", havingValue = "true")
public class WorkflowDirectoryController {
    private final AccountRepository accounts;
    private final JdbcTemplate db;
    public WorkflowDirectoryController(AccountRepository accounts, JdbcTemplate db) {
        this.accounts = accounts;
        this.db = db;
    }
    public record Staff(UUID id, boolean enabled, List<String> roles, UUID departmentId) {}
    public record EligibleAgent(UUID id, String firstName, String lastName) {}
    public record AgentQuery(UUID departmentId, int page, int size, List<UUID> excluded) {}

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    @PostMapping("/internal/workflow/staff/eligible-agents")
    public ResponseEntity<Page<EligibleAgent>> eligibleAgents(@RequestBody AgentQuery query) {
        if (query.departmentId() == null || query.page() < 0 || query.size() < 1 || query.size() > 100
                || query.excluded() == null || query.excluded().size() > 1000
                || query.excluded().stream().anyMatch(java.util.Objects::isNull)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid agent query");
        }
        String excluded = query.excluded().stream().map(UUID::toString).collect(Collectors.joining(",", "{", "}"));
        String scope = """
                FROM users u JOIN user_roles ur ON ur.user_id=u.id JOIN roles r ON r.id=ur.role_id
                WHERE u.department_id=? AND u.enabled AND r.name='AGENT'
                  AND (SELECT count(*) FROM user_roles WHERE user_id=u.id)=1
                  AND u.id <> ALL (CAST(? AS uuid[]))
                """;
        long total = db.queryForObject("SELECT count(*) " + scope, Long.class, query.departmentId(), excluded);
        var items = db.query("SELECT u.id,u.first_name,u.last_name " + scope
                        + "ORDER BY u.last_name,u.first_name,u.id LIMIT ? OFFSET ?",
                (rows, index) -> new EligibleAgent(rows.getObject(1, UUID.class), rows.getString(2), rows.getString(3)),
                query.departmentId(), excluded, query.size(), (long) query.page() * query.size());
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(
                new Page<>(items, query.page(), query.size(), total, (int) Math.ceilDiv(total, query.size())));
    }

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
