package ma.civicsignal.reportservice.storage;

import static ma.civicsignal.reportservice.storage.PhotoStorageException.Reason.*;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

import io.minio.ListObjectsArgs;
import io.minio.MakeBucketArgs;
import io.minio.MinioClient;
import io.minio.PutObjectArgs;
import io.minio.StatObjectArgs;
import io.minio.admin.MinioAdminClient;
import io.minio.admin.UserInfo;
import io.minio.errors.ErrorResponseException;
import java.awt.Color;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;
import javax.imageio.ImageIO;
import ma.civicsignal.reportservice.repository.AttachmentRepository;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.containers.wait.strategy.Wait;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.utility.DockerImageName;

@Testcontainers
class ReportPhotoStorageTest {
    private static final int PORT = 9000;
    private static final String BUCKET = "civicsignal-report-photos";
    private static final String ROOT_USER = "test-bootstrap";
    private static final String ROOT_SECRET = UUID.randomUUID().toString();
    private static final String SERVICE_USER = "test-report-storage";
    private static final String SERVICE_SECRET = UUID.randomUUID().toString();
    private static final byte[] WEBP = Base64.getDecoder().decode(
            "UklGRjwAAABXRUJQVlA4IDAAAAAQAgCdASoCAAIAAUAmJaACdLoB+AH4AAPIAP7u09/+0shCuv+g1/9rP85R/8kgAAA=");

    @Container
    private static final GenericContainer<?> MINIO = new GenericContainer<>(
            DockerImageName.parse("civicsignal/minio:RELEASE.2025-10-15T17-29-55Z"))
            .withEnv("MINIO_ROOT_USER", ROOT_USER)
            .withEnv("MINIO_ROOT_PASSWORD", ROOT_SECRET)
            .withCommand("server", "/data")
            .withExposedPorts(PORT)
            .waitingFor(Wait.forHttp("/minio/health/ready").forPort(PORT).withStartupTimeout(Duration.ofSeconds(60)));

    private static MinioClient bootstrap;

    @BeforeAll
    static void setupPrivateBucketAndRestrictedUser() throws Exception {
        bootstrap = client(ROOT_USER, ROOT_SECRET);
        bootstrap.makeBucket(MakeBucketArgs.builder().bucket(BUCKET).build());
        var admin = MinioAdminClient.builder().endpoint(endpoint()).credentials(ROOT_USER, ROOT_SECRET).build();
        String policy = Files.readString(Path.of("../../infrastructure/minio/report-photos-policy.json"));
        admin.addCannedPolicy("report-photos-test", policy);
        admin.addUser(SERVICE_USER, UserInfo.Status.ENABLED, SERVICE_SECRET, null, null);
        admin.setPolicy(SERVICE_USER, false, "report-photos-test");
    }

    @AfterAll
    static void closeBootstrap() throws Exception {
        if (bootstrap != null) {
            bootstrap.close();
        }
    }

    @Test
    void storesOnlyValidatedPhotosUnderGeneratedKeysAndKeepsObjectsPrivate() throws Exception {
        var reportId = UUID.randomUUID();
        byte[] jpeg = image("jpeg");
        byte[] png = image("png");
        try (var storage = storage(client(SERVICE_USER, SERVICE_SECRET), mock(AttachmentRepository.class));
             var http = HttpClient.newHttpClient()) {
            var photos = storage.storeBatch(reportId, List.of(
                    upload("C:\\fakepath\\photo.jpg", "image/jpeg", jpeg),
                    upload("picture.png", "image/png", png),
                    upload("photo.webp", "image/webp", WEBP)));
            assertThat(photos).extracting(ReportPhotoStorage.StoredPhoto::fileName)
                    .containsExactly("photo.jpg", "picture.png", "photo.webp");
            assertThat(photos).extracting(ReportPhotoStorage.StoredPhoto::sizeBytes)
                    .containsExactly((long) jpeg.length, (long) png.length, (long) WEBP.length);
            assertThat(photos).extracting(ReportPhotoStorage.StoredPhoto::objectKey).doesNotHaveDuplicates();
            for (var photo : photos) {
                assertThat(photo.objectKey()).matches("reports/" + reportId + "/[0-9a-f-]{36}\\.(jpg|png|webp)");
                var remote = bootstrap.statObject(StatObjectArgs.builder().bucket(BUCKET).object(photo.objectKey()).build());
                assertThat(remote.contentType()).isEqualTo(photo.contentType());
                assertThat(remote.size()).isEqualTo(photo.sizeBytes());
                var unsigned = URI.create(endpoint() + "/" + BUCKET + "/" + photo.objectKey());
                assertThat(get(http, unsigned).statusCode()).isEqualTo(403);
            }
            try (var limited = client(SERVICE_USER, SERVICE_SECRET)) {
                assertThatThrownBy(() -> limited.putObject(PutObjectArgs.builder().bucket(BUCKET)
                        .object("outside-report-prefix/fixture.png").stream(new ByteArrayInputStream(png), png.length, -1).build()))
                        .isInstanceOfSatisfying(ErrorResponseException.class,
                                failure -> assertThat(failure.errorResponse().code()).isEqualTo("AccessDenied"));
            }
            storage.discardBatch(reportId, photos);
            storage.discardBatch(reportId, photos);
            assertThat(keysFor(reportId)).isEmpty();
        }
    }

    @Test
    void rejectsInvalidBatchesBeforeWritingAnyObjects() throws Exception {
        var reportId = UUID.randomUUID();
        byte[] png = image("png");
        var valid = upload("normal.png", "image/png", png);
        try (var storage = storage(client(SERVICE_USER, SERVICE_SECRET), mock(AttachmentRepository.class))) {
            assertRejected(INVALID_PHOTO_COUNT, () -> storage.storeBatch(reportId, List.of()));
            assertRejected(INVALID_PHOTO_COUNT, () -> storage.storeBatch(reportId, List.of(valid, valid, valid, valid, valid, valid)));
            assertRejected(IMAGE_TOO_LARGE, () -> storage.storeBatch(reportId, List.of(valid,
                    upload("large.png", "image/png", new byte[PhotoValidator.MAX_IMAGE_BYTES + 1]))));
            var inaccurateSize = new MockMultipartFile("photos", "large.png", "image/png",
                    new byte[PhotoValidator.MAX_IMAGE_BYTES + 1]) {
                @Override
                public long getSize() {
                    return 1;
                }
            };
            assertRejected(IMAGE_TOO_LARGE, () -> storage.storeBatch(reportId, List.of(inaccurateSize)));
            assertRejected(UNSUPPORTED_IMAGE, () -> storage.storeBatch(reportId,
                    List.of(valid, upload("mismatch.jpg", "image/jpeg", png))));
            assertRejected(INVALID_IMAGE, () -> storage.storeBatch(reportId,
                    List.of(valid, upload("truncated.png", "image/png", Arrays.copyOf(png, 32)))));
            assertRejected(UNSUPPORTED_IMAGE, () -> storage.storeBatch(reportId,
                    List.of(upload("photo.svg", "image/svg+xml", png))));
            assertThat(keysFor(reportId)).isEmpty();
        }
    }

    @Test
    void cleansPreviouslyCommittedObjectsAndTheAmbiguousLastWrite() throws Exception {
        var reportId = UUID.randomUUID();
        var calls = new AtomicInteger();
        var unreliable = spy(client(SERVICE_USER, SERVICE_SECRET));
        doAnswer(invocation -> {
            Object result = invocation.callRealMethod();
            if (calls.incrementAndGet() == 2) {
                throw new IOException("Synthetic lost response after the server accepted the object");
            }
            return result;
        }).when(unreliable).putObject(any(PutObjectArgs.class));
        try (var storage = storage(unreliable, mock(AttachmentRepository.class))) {
            var png = upload("one.png", "image/png", image("png"));
            assertRejected(STORAGE_UNAVAILABLE, () -> storage.storeBatch(reportId, List.of(png, png)));
            assertThat(calls).hasValue(2);
            assertThat(keysFor(reportId)).isEmpty();
        }
    }

    @Test
    void signsAGetForTheReportOwnerAndTheServerEnforcesExpiry() throws Exception {
        var reportId = UUID.randomUUID();
        var attachmentId = UUID.randomUUID();
        var owner = UUID.randomUUID();
        var attachments = mock(AttachmentRepository.class);
        try (var storage = storage(client(SERVICE_USER, SERVICE_SECRET), attachments);
             var http = HttpClient.newHttpClient()) {
            byte[] png = image("png");
            var photos = storage.storeBatch(reportId, List.of(upload("test.png", "image/png", png)));
            String key = photos.getFirst().objectKey();
            when(attachments.findOwnedObjectKey(attachmentId, reportId, owner)).thenReturn(Optional.of(key));
            assertRejected(AUTHENTICATION_REQUIRED, () -> storage.issueCitizenDownload(null, reportId, attachmentId));
            assertRejected(FORBIDDEN, () -> storage.issueCitizenDownload(authenticate(owner, "AGENT"), reportId, attachmentId));
            assertRejected(ATTACHMENT_NOT_FOUND,
                    () -> storage.issueCitizenDownload(authenticate(UUID.randomUUID(), "CITIZEN"), reportId, attachmentId));
            assertRejected(ATTACHMENT_NOT_FOUND,
                    () -> storage.issueCitizenDownload(authenticate(owner, "CITIZEN"), UUID.randomUUID(), attachmentId));
            when(attachments.findOwnedObjectKey(attachmentId, reportId, owner)).thenReturn(
                    Optional.of("reports/" + reportId + "/../other-report.png"));
            assertRejected(ATTACHMENT_NOT_FOUND,
                    () -> storage.issueCitizenDownload(authenticate(owner, "CITIZEN"), reportId, attachmentId));
            when(attachments.findOwnedObjectKey(attachmentId, reportId, owner)).thenReturn(Optional.of(key));

            var download = storage.issueCitizenDownload(authenticate(owner, "CITIZEN"), reportId, attachmentId);
            var retrieved = get(http, download.downloadUrl());
            assertThat(retrieved.statusCode()).isEqualTo(200);
            assertThat(retrieved.body()).isEqualTo(png);
            assertThat(retrieved.headers().firstValue("Cache-Control")).contains("private, no-store");
            assertThat(retrieved.headers().firstValue("Content-Disposition")).contains("attachment");
            assertThat(download.expiresAt()).isBetween(Instant.now().minusSeconds(1), Instant.now().plusSeconds(5));

            long untilExpired = Duration.between(Instant.now(), download.expiresAt().plusSeconds(2)).toMillis();
            if (untilExpired > 0) {
                Thread.sleep(untilExpired);
            }
            assertThat(get(http, download.downloadUrl()).statusCode()).isEqualTo(403);
            storage.discardBatch(reportId, photos);
        }
    }

    private List<String> keysFor(UUID reportId) throws Exception {
        var keys = new ArrayList<String>();
        for (var result : bootstrap.listObjects(ListObjectsArgs.builder().bucket(BUCKET)
                .prefix("reports/" + reportId + "/").recursive(true).build())) {
            keys.add(result.get().objectName());
        }
        return keys;
    }

    private static JwtAuthenticationToken authenticate(UUID subject, String role) {
        var jwt = Jwt.withTokenValue("synthetic-access-token").header("alg", "RS256").subject(subject.toString()).build();
        return new JwtAuthenticationToken(jwt, List.of(new SimpleGrantedAuthority("ROLE_" + role)));
    }

    private static ReportPhotoStorage storage(MinioClient client, AttachmentRepository attachments) {
        return new ReportPhotoStorage(client, attachments, BUCKET, Duration.ofSeconds(5), Clock.systemUTC());
    }

    private static MinioClient client(String user, String secret) {
        return MinioClient.builder().endpoint(endpoint()).credentials(user, secret).region("us-east-1").build();
    }

    private static String endpoint() {
        return "http://" + MINIO.getHost() + ":" + MINIO.getMappedPort(PORT);
    }

    private static MockMultipartFile upload(String name, String type, byte[] bytes) {
        return new MockMultipartFile("photos", name, type, bytes);
    }

    private static byte[] image(String format) throws IOException {
        var image = new BufferedImage(3, 3, BufferedImage.TYPE_INT_RGB);
        image.setRGB(1, 1, Color.BLUE.getRGB());
        var buffer = new ByteArrayOutputStream();
        assertThat(ImageIO.write(image, format, buffer)).isTrue();
        return buffer.toByteArray();
    }

    private static HttpResponse<byte[]> get(HttpClient http, URI url) throws Exception {
        return http.send(HttpRequest.newBuilder(url).timeout(Duration.ofSeconds(5)).GET().build(),
                HttpResponse.BodyHandlers.ofByteArray());
    }

    private static void assertRejected(PhotoStorageException.Reason expected, Runnable action) {
        assertThatThrownBy(action::run).isInstanceOfSatisfying(PhotoStorageException.class,
                failure -> assertThat(failure.getReason()).isEqualTo(expected));
    }
}
