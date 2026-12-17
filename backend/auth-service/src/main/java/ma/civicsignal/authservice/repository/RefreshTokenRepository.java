package ma.civicsignal.authservice.repository;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import ma.civicsignal.authservice.entity.RefreshToken;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface RefreshTokenRepository extends JpaRepository<RefreshToken, UUID> {
    Optional<RefreshToken> findByTokenDigest(String tokenDigest);

    List<RefreshToken> findAllByAccountIdAndFamilyId(UUID accountId, UUID familyId);

    @Query("select token.account.id from RefreshToken token where token.tokenDigest = :digest")
    Optional<UUID> findAccountIdByDigest(@Param("digest") String digest);

    @Modifying
    @Query("""
            update RefreshToken token set token.revoked = true, token.revokedAt = greatest(token.createdAt, :now)
            where token.account.id = :accountId and token.familyId = :familyId and token.revoked = false
            """)
    int revokeFamily(@Param("accountId") UUID accountId, @Param("familyId") UUID familyId, @Param("now") Instant now);

    @Modifying
    @Query("""
            update RefreshToken token set token.revoked = true, token.revokedAt = greatest(token.createdAt, :now)
            where token.account.id = :accountId and token.revoked = false
            """)
    int revokeAllSessions(@Param("accountId") UUID accountId, @Param("now") Instant now);
}
