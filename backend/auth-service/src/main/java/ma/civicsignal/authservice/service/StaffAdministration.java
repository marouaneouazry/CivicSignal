package ma.civicsignal.authservice.service;

import java.time.Clock;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.authservice.dto.StaffDirectory.*;
import ma.civicsignal.authservice.entity.RoleName;
import ma.civicsignal.authservice.exception.AuthFailure;
import ma.civicsignal.authservice.repository.AccountRepository;
import ma.civicsignal.authservice.repository.RefreshTokenRepository;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class StaffAdministration {
    private final StaffAdminAuthorization authorization;
    private final AccountRepository accounts;
    private final RefreshTokenRepository refreshTokens;
    private final StaffAudit audit;
    private final Clock clock;

    public StaffAdministration(StaffAdminAuthorization authorization, AccountRepository accounts,
                               RefreshTokenRepository refreshTokens, StaffAudit audit, Clock clock) {
        this.authorization = authorization;
        this.accounts = accounts;
        this.refreshTokens = refreshTokens;
        this.audit = audit;
        this.clock = clock;
    }

    @Transactional
    public Page<Staff> list(JwtAuthenticationToken caller, RoleName role, Boolean enabled, int page, int size) {
        authorization.requireAdmin(caller);
        checkPage(page, size);
        var roles = role == null ? StaffAdminAuthorization.STAFF_ROLES
                : Set.of(StaffAdminAuthorization.validateRole(role));
        var result = accounts.findStaff(roles, enabled, PageRequest.of(page, size, Sort.by("email", "id")));
        return new Page<>(result.map(Staff::from).getContent(), page, size, result.getTotalElements(),
                result.getTotalPages());
    }

    @Transactional
    public Staff get(JwtAuthenticationToken caller, UUID id) {
        authorization.requireAdmin(caller);
        return Staff.from(authorization.staff(id));
    }

    @Transactional
    public Staff update(JwtAuthenticationToken caller, UUID id, Profile profile) {
        UUID actor = authorization.requireAdmin(caller);
        var account = authorization.staff(id);
        if (account.isEnabled() != profile.enabled()) {
            throw new AuthFailure(AuthFailure.Reason.WORKFLOW_SAFEGUARD_UNAVAILABLE);
        }
        if (account.updateProfile(profile.firstName(), profile.lastName(), profile.phone())) {
            audit.record(actor, id, null, StaffAudit.Action.PROFILE_UPDATED);
        }
        return Staff.from(account);
    }

    @Transactional
    public Staff changeRole(JwtAuthenticationToken caller, UUID id, Roles input) {
        authorization.requireAdmin(caller);
        var staff = authorization.staff(id);
        RoleName role = StaffAdminAuthorization.validateRole(input.roles().getFirst());
        if (staff.getRoles().iterator().next().getName() != role) {
            throw new AuthFailure(AuthFailure.Reason.WORKFLOW_SAFEGUARD_UNAVAILABLE);
        }
        return Staff.from(staff);
    }

    @Transactional
    public Staff changeDepartment(JwtAuthenticationToken caller, UUID id, Department input) {
        authorization.requireAdmin(caller);
        var staff = authorization.staff(id);
        if (!Objects.equals(staff.getDepartmentId(), input.departmentId())) {
            throw new AuthFailure(AuthFailure.Reason.WORKFLOW_SAFEGUARD_UNAVAILABLE);
        }
        return Staff.from(staff);
    }

    @Transactional
    public void disable(JwtAuthenticationToken caller, UUID id) {
        UUID actor = authorization.requireAdmin(caller);
        if (authorization.staff(id).isEnabled()) {
            throw new AuthFailure(AuthFailure.Reason.WORKFLOW_SAFEGUARD_UNAVAILABLE);
        }
        revokeSessions(actor, id);
    }

    @Transactional
    public void revokeSessions(JwtAuthenticationToken caller, UUID id) {
        UUID actor = authorization.requireAdmin(caller);
        authorization.staff(id);
        revokeSessions(actor, id);
    }

    private void revokeSessions(UUID actor, UUID id) {
        if (refreshTokens.revokeAllSessions(id, clock.instant()) > 0) {
            audit.record(actor, id, null, StaffAudit.Action.SESSIONS_REVOKED);
        }
    }

    static void checkPage(int page, int size) {
        if (page < 0 || size < 1 || size > 100 || (long) page * size > Integer.MAX_VALUE) {
            throw new AuthFailure(AuthFailure.Reason.INVALID_QUERY);
        }
    }
}
