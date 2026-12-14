package ma.civicsignal.authservice.repository;

import java.util.Optional;
import java.util.UUID;
import ma.civicsignal.authservice.entity.Account;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface AccountRepository extends JpaRepository<Account, UUID> {
    @Query(value = "SELECT * FROM users WHERE normalized_email = lower(btrim(:email))", nativeQuery = true)
    Optional<Account> findByNormalizedEmail(@Param("email") String email);
}
