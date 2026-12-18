package ma.civicsignal.authservice.service;

import static ma.civicsignal.authservice.exception.AuthFailure.Reason.*;
import static ma.civicsignal.authservice.service.StaffAudit.Action.*;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.UUID;
import ma.civicsignal.authservice.dto.StaffDirectory.*;
import ma.civicsignal.authservice.entity.Account;
import ma.civicsignal.authservice.entity.RoleName;
import ma.civicsignal.authservice.exception.AuthFailure;
import ma.civicsignal.authservice.repository.AccountRepository;
import ma.civicsignal.authservice.repository.RoleRepository;
import org.jspecify.annotations.Nullable;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class StaffInvitations {
    private static final Duration LIFETIME = Duration.ofHours(24);
    private static final String COLUMNS = "id, email, intended_role, issued_at, expires_at, revoked_at, accepted_at";
    private final StaffAdminAuthorization authorization;
    private final AccountRepository accounts;
    private final RoleRepository roles;
    private final PasswordEncoder passwords;
    private final StaffAudit audit;
    private final JdbcTemplate db;
    private final Clock clock;

    public StaffInvitations(StaffAdminAuthorization authorization, AccountRepository accounts, RoleRepository roles,
                            PasswordEncoder passwords, StaffAudit audit, JdbcTemplate db, Clock clock) {
        this.authorization = authorization;
        this.accounts = accounts;
        this.roles = roles;
        this.passwords = passwords;
        this.audit = audit;
        this.db = db;
        this.clock = clock;
    }

    @Transactional
    public Page<Invitation> list(JwtAuthenticationToken caller, int page, int size) {
        authorization.requireAdmin(caller);
        StaffAdministration.checkPage(page, size);
        var now = now();
        long total = db.queryForObject("SELECT count(*) FROM staff_invitations", Long.class);
        var items = db.query("SELECT " + COLUMNS + """
                 FROM staff_invitations ORDER BY issued_at DESC, id LIMIT ? OFFSET ?
                """, (rows, index) -> read(rows, index).view(now), size, (long) page * size);
        int pages = (int) Math.ceilDiv(total, size);
        return new Page<>(items, page, size, total, pages);
    }

    @Transactional
    public Issued issue(JwtAuthenticationToken caller, Invite input) {
        UUID actor = authorization.requireAdmin(caller);
        RoleName role = StaffAdminAuthorization.validateRole(input.role());
        requireUnusedEmail(input.email());
        var id = UUID.randomUUID();
        var token = OpaqueToken.generate();
        var now = now();
        var expiry = now.plus(LIFETIME);
        int inserted = db.update("""
                INSERT INTO staff_invitations(id, email, intended_role, token_digest, issued_by, issued_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (email) DO NOTHING
                """, id, input.email(), role.name(), OpaqueToken.digest(token), actor, Timestamp.from(now),
                Timestamp.from(expiry));
        if (inserted == 0) {
            throw new AuthFailure(INVITATION_CONFLICT);
        }
        audit.record(actor, null, id, INVITATION_ISSUED);
        return new Issued(new Invitation(id, input.email(), role, now, expiry, State.PENDING), token);
    }

    @Transactional
    public Issued reissue(JwtAuthenticationToken caller, UUID id) {
        UUID actor = authorization.requireAdmin(caller);
        var invitation = byId(id);
        ensureUnspent(invitation);
        requireUnusedEmail(invitation.email());
        var token = OpaqueToken.generate();
        var now = now();
        var expiry = now.plus(LIFETIME);
        db.update("""
                UPDATE staff_invitations SET token_digest=?, issued_by=?, issued_at=?, expires_at=?, revoked_at=NULL
                WHERE id=?
                """, OpaqueToken.digest(token), actor, Timestamp.from(now), Timestamp.from(expiry), id);
        audit.record(actor, null, id, INVITATION_REISSUED);
        return new Issued(new Invitation(id, invitation.email(), invitation.role(), now, expiry, State.PENDING), token);
    }

    @Transactional
    public void revoke(JwtAuthenticationToken caller, UUID id) {
        UUID actor = authorization.requireAdmin(caller);
        var invitation = byId(id);
        ensureUnspent(invitation);
        if (invitation.revokedAt() == null) {
            db.update("UPDATE staff_invitations SET revoked_at=? WHERE id=?", Timestamp.from(now()), id);
            audit.record(actor, null, id, INVITATION_REVOKED);
        }
    }

    @Transactional
    public void accept(Accept input) {
        if (!OpaqueToken.valid(input.token())) {
            throw new AuthFailure(INVALID_INVITATION);
        }
        var matches = db.query("SELECT " + COLUMNS + " FROM staff_invitations WHERE token_digest=? FOR UPDATE",
                this::read, OpaqueToken.digest(input.token()));
        if (matches.isEmpty()) {
            throw new AuthFailure(INVALID_INVITATION);
        }
        var invitation = matches.getFirst();
        if (invitation.view(now()).state() != State.PENDING
                || accounts.findIdByNormalizedEmail(invitation.email()).isPresent()) {
            throw new AuthFailure(INVALID_INVITATION);
        }
        var role = roles.findByName(invitation.role()).orElseThrow();
        var account = Account.pendingStaff(invitation.email(), passwords.encode(input.password()), input.firstName(),
                input.lastName(), input.phone(), role);
        try {
            accounts.saveAndFlush(account);
        } catch (DataIntegrityViolationException failure) {
            if (AuthService.emailConflict(failure)) {
                throw new AuthFailure(INVALID_INVITATION);
            }
            throw failure;
        }
        Instant acceptedAt = now();
        if (!acceptedAt.isBefore(invitation.expiresAt())) {
            throw new AuthFailure(INVALID_INVITATION);
        }
        db.update("UPDATE staff_invitations SET accepted_at=?, accepted_account_id=? WHERE id=?",
                Timestamp.from(acceptedAt), account.getId(), invitation.id());
        audit.record(account.getId(), account.getId(), invitation.id(), INVITATION_ACCEPTED);
    }

    private Row byId(UUID id) {
        var matches = db.query("SELECT " + COLUMNS + " FROM staff_invitations WHERE id=? FOR UPDATE", this::read, id);
        if (matches.isEmpty()) {
            throw new AuthFailure(INVITATION_NOT_FOUND);
        }
        return matches.getFirst();
    }

    private void requireUnusedEmail(String email) {
        if (accounts.findIdByNormalizedEmail(email).isPresent()) {
            throw new AuthFailure(INVITATION_CONFLICT);
        }
    }

    private static void ensureUnspent(Row invitation) {
        if (invitation.acceptedAt() != null) {
            throw new AuthFailure(INVITATION_CONFLICT);
        }
    }

    private Row read(ResultSet rows, int index) throws SQLException {
        return new Row(rows.getObject("id", UUID.class), rows.getString("email"),
                RoleName.valueOf(rows.getString("intended_role")), rows.getTimestamp("issued_at").toInstant(),
                rows.getTimestamp("expires_at").toInstant(), instant(rows.getTimestamp("revoked_at")),
                instant(rows.getTimestamp("accepted_at")));
    }

    private static @Nullable Instant instant(@Nullable Timestamp timestamp) {
        return timestamp == null ? null : timestamp.toInstant();
    }

    private Instant now() {
        return clock.instant().truncatedTo(ChronoUnit.MICROS);
    }

    private record Row(UUID id, String email, RoleName role, Instant issuedAt, Instant expiresAt,
                       @Nullable Instant revokedAt, @Nullable Instant acceptedAt) {
        Invitation view(Instant now) {
            State state;
            if (acceptedAt != null) {
                state = State.ACCEPTED;
            } else if (revokedAt != null) {
                state = State.REVOKED;
            } else {
                state = expiresAt.isAfter(now) ? State.PENDING : State.EXPIRED;
            }
            return new Invitation(id, email, role, issuedAt, expiresAt, state);
        }
    }
}
