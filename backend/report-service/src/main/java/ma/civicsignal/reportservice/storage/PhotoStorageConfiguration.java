package ma.civicsignal.reportservice.storage;

import io.minio.MinioClient;
import java.net.URI;
import java.time.Clock;
import java.time.Duration;
import java.util.Locale;
import java.util.Set;
import ma.civicsignal.reportservice.repository.AttachmentRepository;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration(proxyBeanMethods = false)
@ConditionalOnProperty(prefix = "civicsignal.report.photos", name = "enabled", havingValue = "true")
class PhotoStorageConfiguration {
    @Bean
    ReportPhotoStorage reportPhotoStorage(
            AttachmentRepository attachments,
            @Value("${civicsignal.report.photos.endpoint}") URI endpoint,
            @Value("${civicsignal.report.photos.bucket}") String bucket,
            @Value("${civicsignal.report.photos.access-key}") String accessKey,
            @Value("${civicsignal.report.photos.secret-key}") String secretKey,
            @Value("${civicsignal.report.photos.region}") String region) {
        if (accessKey.isBlank() || secretKey.isBlank()) {
            throw new IllegalStateException("Report photo storage requires dedicated MinIO credentials");
        }
        if (!bucket.matches("[a-z0-9][a-z0-9-]{1,61}[a-z0-9]") || region.isBlank()) {
            throw new IllegalStateException("Report photo storage requires a valid bucket name and region");
        }
        validateEndpoint(endpoint);
        var client = MinioClient.builder().endpoint(endpoint.toString())
                .credentials(accessKey, secretKey).region(region).build();
        client.setTimeout(3_000, 10_000, 10_000);
        return new ReportPhotoStorage(client, attachments, bucket, Duration.ofMinutes(5), Clock.systemUTC());
    }

    static void validateEndpoint(URI endpoint) {
        String host = endpoint.getHost();
        String scheme = endpoint.getScheme();
        boolean loopbackHttp = "http".equalsIgnoreCase(scheme) && host != null
                && Set.of("localhost", "127.0.0.1", "[::1]").contains(host.toLowerCase(Locale.ROOT));
        String path = endpoint.getRawPath();
        if (host == null || endpoint.getRawUserInfo() != null || endpoint.getRawQuery() != null
                || endpoint.getRawFragment() != null || (!path.isEmpty() && !"/".equals(path))
                || (!"https".equalsIgnoreCase(scheme) && !loopbackHttp)) {
            throw new IllegalStateException("Report photo endpoint must be an HTTPS origin or a local loopback HTTP origin");
        }
    }
}
