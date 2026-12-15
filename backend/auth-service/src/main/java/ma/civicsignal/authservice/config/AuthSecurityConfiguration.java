package ma.civicsignal.authservice.config;

import com.nimbusds.jose.JOSEException;
import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.jwk.JWK;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.source.ImmutableJWKSet;
import java.io.IOException;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.interfaces.RSAPrivateCrtKey;
import java.security.interfaces.RSAPublicKey;
import java.security.spec.RSAPublicKeySpec;
import java.time.Clock;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.converter.RsaKeyConverters;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.oauth2.jwt.JwtEncoder;
import org.springframework.security.oauth2.jwt.NimbusJwtEncoder;

@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(AuthProperties.class)
public class AuthSecurityConfiguration {
    @Bean
    PasswordEncoder passwordEncoder() {
        return new BCryptPasswordEncoder(12);
    }

    @Bean
    Clock authClock() {
        return Clock.systemUTC();
    }

    @Bean
    RSAKey authSigningKey(AuthProperties properties) throws IOException, GeneralSecurityException, JOSEException {
        try (var input = properties.privateKey().getInputStream()) {
            if (!(RsaKeyConverters.pkcs8().convert(input) instanceof RSAPrivateCrtKey privateKey)
                    || privateKey.getModulus().bitLength() < 2048) {
                throw new IllegalStateException("Auth requires a persistent RSA private key of at least 2048 bits");
            }

            var publicSpec = new RSAPublicKeySpec(privateKey.getModulus(), privateKey.getPublicExponent());
            var publicKey = (RSAPublicKey) KeyFactory.getInstance("RSA").generatePublic(publicSpec);
            return new RSAKey.Builder(publicKey)
                    .privateKey(privateKey)
                    .algorithm(JWSAlgorithm.RS256)
                    .keyIDFromThumbprint()
                    .build();
        }
    }

    @Bean
    JwtEncoder accessTokenEncoder(RSAKey authSigningKey) {
        return new NimbusJwtEncoder(new ImmutableJWKSet<>(new JWKSet(authSigningKey)));
    }

    @Bean
    JWKSet authVerificationKeys(RSAKey authSigningKey, AuthProperties properties) throws IOException, JOSEException {
        var publicKeys = new LinkedHashMap<String, JWK>();
        publicKeys.put(authSigningKey.getKeyID(), authSigningKey.toPublicJWK());
        for (var location : properties.retiredPublicKeys()) {
            try (var input = location.getInputStream()) {
                var publicKey = RsaKeyConverters.x509().convert(input);
                if (publicKey == null || publicKey.getModulus().bitLength() < 2048) {
                    throw new IllegalStateException("Retired verification keys must be RSA public keys of at least 2048 bits");
                }
                var jwk = new RSAKey.Builder(publicKey).algorithm(JWSAlgorithm.RS256).keyIDFromThumbprint().build();
                publicKeys.putIfAbsent(jwk.getKeyID(), jwk);
            }
        }
        return new JWKSet(new ArrayList<>(publicKeys.values()));
    }
}
