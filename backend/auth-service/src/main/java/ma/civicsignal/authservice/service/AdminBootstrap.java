package ma.civicsignal.authservice.service;

import jakarta.validation.Validator;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.authservice.dto.RegisterRequest;
import ma.civicsignal.authservice.entity.Account;
import ma.civicsignal.authservice.entity.RoleName;
import ma.civicsignal.authservice.exception.AuthFailure;
import ma.civicsignal.authservice.repository.AccountRepository;
import ma.civicsignal.authservice.repository.RoleRepository;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class AdminBootstrap {
    private static final long FIRST_ADMIN_LOCK = 721386024203L;
    private final AccountRepository accounts;
    private final RoleRepository roles;
    private final PasswordEncoder passwords;
    private final StaffAudit audit;
    private final Validator validation;
    private final JdbcTemplate db;

    public AdminBootstrap(AccountRepository accounts, RoleRepository roles, PasswordEncoder passwords,
                          StaffAudit audit, Validator validation, JdbcTemplate db) {
        this.accounts = accounts;
        this.roles = roles;
        this.passwords = passwords;
        this.audit = audit;
        this.validation = validation;
        this.db = db;
    }

    @Transactional
    public UUID provision(RegisterRequest input) {
        if (!validation.validate(input).isEmpty()) {
            throw new AuthFailure(AuthFailure.Reason.INVALID_BOOTSTRAP_INPUT);
        }
        db.query("SELECT pg_advisory_xact_lock(?)", rows -> { }, FIRST_ADMIN_LOCK);
        if (accounts.existsByRoles_Name(RoleName.ADMIN)) {
            throw new AuthFailure(AuthFailure.Reason.ADMIN_ALREADY_EXISTS);
        }
        var role = roles.findByName(RoleName.ADMIN).orElseThrow();
        var account = new Account(input.email(), passwords.encode(input.password()),
                input.firstName(), input.lastName(), input.phone(), Set.of(role));
        try {
            accounts.saveAndFlush(account);
        } catch (DataIntegrityViolationException failure) {
            if (AuthService.emailConflict(failure)) {
                throw new AuthFailure(AuthFailure.Reason.EMAIL_ALREADY_REGISTERED);
            }
            throw failure;
        }
        audit.record(null, account.getId(), null, StaffAudit.Action.ADMIN_BOOTSTRAPPED);
        return account.getId();
    }
}
