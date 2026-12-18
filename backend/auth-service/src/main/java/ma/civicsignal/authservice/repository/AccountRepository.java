package ma.civicsignal.authservice.repository;

import jakarta.persistence.LockModeType;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.authservice.entity.Account;
import ma.civicsignal.authservice.entity.RoleName;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface AccountRepository extends JpaRepository<Account, UUID> {
    @Query(value = "SELECT * FROM users WHERE normalized_email = lower(btrim(:email))", nativeQuery = true)
    Optional<Account> findByNormalizedEmail(@Param("email") String email);

    @Query(value = "SELECT id FROM users WHERE normalized_email = lower(btrim(:email))", nativeQuery = true)
    Optional<UUID> findIdByNormalizedEmail(@Param("email") String email);

    boolean existsByRoles_Name(RoleName role);

    @Query("""
            select account from Account account join account.roles role
            where size(account.roles) = 1 and role.name in :roles
              and (:enabled is null or account.enabled = :enabled)
            """)
    Page<Account> findStaff(@Param("roles") Set<RoleName> roles, @Param("enabled") Boolean enabled, Pageable page);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("""
            select account from Account account where account.id = :id and size(account.roles) = 1
              and exists (select role.id from Role role where role member of account.roles and role.name in :roles)
            """)
    Optional<Account> findLockedStaff(@Param("id") UUID id, @Param("roles") Set<RoleName> roles);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    Optional<Account> findLockedById(UUID id);
}
