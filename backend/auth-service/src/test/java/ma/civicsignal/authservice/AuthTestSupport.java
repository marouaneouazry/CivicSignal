package ma.civicsignal.authservice;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.GeneralSecurityException;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.util.Base64;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.testcontainers.postgresql.PostgreSQLContainer;

final class AuthTestSupport {
    private AuthTestSupport() {
    }

    static TestSigningKey createSigningKey(Path directory) throws IOException, GeneralSecurityException {
        var generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        KeyPair pair = generator.generateKeyPair();
        String key = Base64.getMimeEncoder(64, new byte[]{'\n'}).encodeToString(pair.getPrivate().getEncoded());
        Path location = Files.writeString(directory.resolve("test-signing.pem"),
                "-----BEGIN PRIVATE KEY-----\n" + key + "\n-----END PRIVATE KEY-----\n");
        return new TestSigningKey(location, pair);
    }

    static ConfigurableApplicationContext startAuth(PostgreSQLContainer postgres, TestSigningKey key) {
        return new SpringApplicationBuilder(AuthServiceApplication.class).run(
                "--spring.config.location=classpath:/application.yml",
                "--spring.config.import=",
                "--spring.datasource.url=" + postgres.getJdbcUrl(),
                "--spring.datasource.username=" + postgres.getUsername(),
                "--spring.datasource.password=" + postgres.getPassword(),
                "--civicsignal.auth.private-key=" + key.location().toUri(),
                "--civicsignal.auth.issuer=https://auth.example.test",
                "--civicsignal.auth.audience=test-civicsignal-api",
                "--civicsignal.auth.allowed-origins=https://portal.example.test",
                "--server.port=0",
                "--server.address=127.0.0.1",
                "--eureka.client.enabled=false",
                "--spring.cloud.discovery.enabled=false");
    }

    record TestSigningKey(Path location, KeyPair pair) {
        @Override
        public String toString() {
            return "TestSigningKey[redacted]";
        }
    }
}
