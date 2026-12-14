package ma.civicsignal.authservice.security;

import com.nimbusds.jose.jwk.RSAKey;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.authservice.config.AuthProperties;
import ma.civicsignal.authservice.dto.SessionResponse;
import ma.civicsignal.authservice.entity.Account;
import org.springframework.security.oauth2.jose.jws.SignatureAlgorithm;
import org.springframework.security.oauth2.jwt.JwsHeader;
import org.springframework.security.oauth2.jwt.JwtClaimsSet;
import org.springframework.security.oauth2.jwt.JwtEncoder;
import org.springframework.security.oauth2.jwt.JwtEncoderParameters;
import org.springframework.stereotype.Component;

@Component
public class AccessTokenIssuer {
    private static final Duration ACCESS_LIFETIME = Duration.ofMinutes(15);

    private final JwtEncoder encoder;
    private final AuthProperties properties;
    private final JwsHeader header;

    public AccessTokenIssuer(JwtEncoder encoder, AuthProperties properties, RSAKey authSigningKey) {
        this.encoder = encoder;
        this.properties = properties;
        this.header = JwsHeader.with(SignatureAlgorithm.RS256).keyId(authSigningKey.getKeyID()).type("JWT").build();
    }

    public SessionResponse issue(Account account, Instant issuedAt) {
        var claims = JwtClaimsSet.builder()
                .issuer(properties.issuer())
                .audience(List.of(properties.audience()))
                .subject(account.getId().toString())
                .claim("roles", account.getRoles().stream().map(role -> role.getName().name()).sorted().toList())
                .issuedAt(issuedAt)
                .expiresAt(issuedAt.plus(ACCESS_LIFETIME))
                .id(UUID.randomUUID().toString())
                .build();

        var token = encoder.encode(JwtEncoderParameters.from(header, claims));
        return new SessionResponse(token.getTokenValue(), "Bearer", ACCESS_LIFETIME.toSeconds());
    }
}
