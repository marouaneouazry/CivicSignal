package ma.civicsignal.authservice.controller;

import jakarta.validation.Valid;
import java.util.UUID;
import ma.civicsignal.authservice.dto.StaffDirectory.*;
import ma.civicsignal.authservice.entity.RoleName;
import ma.civicsignal.authservice.service.StaffAdministration;
import ma.civicsignal.authservice.service.StaffInvitations;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/users")
public class StaffAdministrationController {
    private final StaffAdministration staff;
    private final StaffInvitations invitations;

    public StaffAdministrationController(StaffAdministration staff, StaffInvitations invitations) {
        this.staff = staff;
        this.invitations = invitations;
    }

    @GetMapping
    public ResponseEntity<Page<Staff>> list(JwtAuthenticationToken caller, @RequestParam(required = false) RoleName role,
            @RequestParam(required = false) Boolean enabled, @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size) {
        return ok(staff.list(caller, role, enabled, page, size));
    }

    @GetMapping("/{id}")
    public ResponseEntity<Staff> get(JwtAuthenticationToken caller, @PathVariable UUID id) {
        return ok(staff.get(caller, id));
    }

    @PutMapping("/{id}")
    public ResponseEntity<Staff> update(JwtAuthenticationToken caller, @PathVariable UUID id,
                                        @Valid @RequestBody Profile profile) {
        return ok(staff.update(caller, id, profile));
    }

    @PutMapping("/{id}/roles")
    public ResponseEntity<Staff> changeRole(JwtAuthenticationToken caller, @PathVariable UUID id,
                                            @Valid @RequestBody Roles roles) {
        return ok(staff.changeRole(caller, id, roles));
    }

    @PutMapping("/{id}/department")
    public ResponseEntity<Staff> changeDepartment(JwtAuthenticationToken caller, @PathVariable UUID id,
                                                  @Valid @RequestBody Department department) {
        return ok(staff.changeDepartment(caller, id, department));
    }

    @DeleteMapping("/{id}")
    public ResponseEntity<Void> disable(JwtAuthenticationToken caller, @PathVariable UUID id) {
        staff.disable(caller, id);
        return noContent();
    }

    @PostMapping("/{id}/sessions/revoke")
    public ResponseEntity<Void> revokeSessions(JwtAuthenticationToken caller, @PathVariable UUID id) {
        staff.revokeSessions(caller, id);
        return noContent();
    }

    @GetMapping("/invitations")
    public ResponseEntity<Page<Invitation>> listInvitations(JwtAuthenticationToken caller,
            @RequestParam(defaultValue = "0") int page, @RequestParam(defaultValue = "20") int size) {
        return ok(invitations.list(caller, page, size));
    }

    @PostMapping("/invitations")
    public ResponseEntity<Issued> invite(JwtAuthenticationToken caller, @Valid @RequestBody Invite input) {
        return ResponseEntity.status(HttpStatus.CREATED).cacheControl(CacheControl.noStore())
                .body(invitations.issue(caller, input));
    }

    @PostMapping("/invitations/{id}/reissue")
    public ResponseEntity<Issued> reissue(JwtAuthenticationToken caller, @PathVariable UUID id) {
        return ok(invitations.reissue(caller, id));
    }

    @DeleteMapping("/invitations/{id}")
    public ResponseEntity<Void> revoke(JwtAuthenticationToken caller, @PathVariable UUID id) {
        invitations.revoke(caller, id);
        return noContent();
    }

    private static <T> ResponseEntity<T> ok(T value) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(value);
    }

    private static ResponseEntity<Void> noContent() {
        return ResponseEntity.noContent().cacheControl(CacheControl.noStore()).build();
    }
}
