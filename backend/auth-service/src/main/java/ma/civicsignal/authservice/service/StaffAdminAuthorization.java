package ma.civicsignal.authservice.service;

import java.util.Set;
import java.util.UUID;
import ma.civicsignal.authservice.entity.Account;
import ma.civicsignal.authservice.entity.RoleName;
import ma.civicsignal.authservice.exception.AuthFailure;
import ma.civicsignal.authservice.repository.AccountRepository;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.stereotype.Component;

@Component
class StaffAdminAuthorization {
    static final Set<RoleName> STAFF_ROLES = Set.of(RoleName.MANAGER, RoleName.AGENT);

    private final AccountRepository accounts;

    StaffAdminAuthorization(AccountRepository accounts) {
        this.accounts = accounts;
    }

    UUID requireAdmin(JwtAuthenticationToken caller) {
        if (caller == null || !caller.isAuthenticated()
                || caller.getAuthorities().stream().noneMatch(role -> "ROLE_ADMIN".equals(role.getAuthority()))) {
            throw new AuthFailure(AuthFailure.Reason.FORBIDDEN);
        }
        UUID id = UUID.fromString(caller.getToken().getSubject());
        var actor = accounts.findLockedById(id)
                .orElseThrow(() -> new AuthFailure(AuthFailure.Reason.FORBIDDEN));
        if (!actor.isEnabled() || actor.getRoles().stream().noneMatch(role -> role.getName() == RoleName.ADMIN)) {
            throw new AuthFailure(AuthFailure.Reason.FORBIDDEN);
        }
        return id;
    }

    Account staff(UUID id) {
        var account = accounts.findLockedStaff(id, STAFF_ROLES)
                .orElseThrow(() -> new AuthFailure(AuthFailure.Reason.STAFF_NOT_FOUND));
        var roles = account.getRoles();
        if (roles.size() != 1 || roles.stream().noneMatch(role -> STAFF_ROLES.contains(role.getName()))) {
            throw new AuthFailure(AuthFailure.Reason.STAFF_NOT_FOUND);
        }
        return account;
    }

    static RoleName validateRole(RoleName role) {
        if (role == null || !STAFF_ROLES.contains(role)) {
            throw new AuthFailure(AuthFailure.Reason.INVALID_STAFF_ROLE);
        }
        return role;
    }
}
