package ma.civicsignal.authservice.service;

import java.time.Clock;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.authservice.dto.StaffDirectory.*;
import ma.civicsignal.authservice.entity.RoleName;
import ma.civicsignal.authservice.exception.AuthFailure;
import ma.civicsignal.authservice.repository.AccountRepository;
import ma.civicsignal.authservice.repository.RefreshTokenRepository;
import ma.civicsignal.authservice.service.WorkflowEligibilityClient.Eligibility;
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
    private final StaffEligibilityOperations operations;

    public StaffAdministration(StaffAdminAuthorization authorization, AccountRepository accounts,
                               RefreshTokenRepository refreshTokens, StaffAudit audit, Clock clock,
                               StaffEligibilityOperations operations) {
        this.authorization = authorization;
        this.accounts = accounts;
        this.refreshTokens = refreshTokens;
        this.audit = audit;
        this.clock = clock;
        this.operations = operations;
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

    public Staff update(JwtAuthenticationToken caller, UUID id, Profile profile) {
        return operations.execute(caller, id, current -> new Eligibility(current.role(), profile.enabled(),
                current.departmentId()), profile, false);
    }

    public Staff changeRole(JwtAuthenticationToken caller, UUID id, Roles input) {
        return operations.execute(caller, id, current -> new Eligibility(
                StaffAdminAuthorization.validateRole(input.roles().getFirst()), current.enabled(), current.departmentId()),
                null, false);
    }

    public Staff changeDepartment(JwtAuthenticationToken caller, UUID id, Department input) {
        return operations.execute(caller, id, current -> new Eligibility(current.role(), current.enabled(),
                input.departmentId()), null, false);
    }

    public void disable(JwtAuthenticationToken caller, UUID id) {
        operations.execute(caller, id, current -> new Eligibility(current.role(), false, current.departmentId()),
                null, true);
    }

    @Transactional
    public void revokeSessions(JwtAuthenticationToken caller, UUID id) {
        UUID actor = authorization.requireAdmin(caller);
        authorization.staff(id);
        operations.requireNoPending(id);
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
