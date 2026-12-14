package ma.civicsignal.authservice.repository;

import java.util.List;
import java.util.Optional;
import java.util.UUID;
import ma.civicsignal.authservice.entity.RefreshToken;
import org.springframework.data.jpa.repository.JpaRepository;

public interface RefreshTokenRepository extends JpaRepository<RefreshToken, UUID> {
    Optional<RefreshToken> findByTokenDigest(String tokenDigest);

    List<RefreshToken> findAllByAccountIdAndFamilyId(UUID accountId, UUID familyId);
}
