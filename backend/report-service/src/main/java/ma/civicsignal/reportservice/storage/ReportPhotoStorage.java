package ma.civicsignal.reportservice.storage;

import static ma.civicsignal.reportservice.storage.PhotoStorageException.Reason.*;

import io.minio.GetPresignedObjectUrlArgs;
import io.minio.MinioClient;
import io.minio.PutObjectArgs;
import io.minio.RemoveObjectArgs;
import io.minio.http.Method;
import java.io.ByteArrayInputStream;
import java.net.URI;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;
import java.util.regex.Pattern;
import ma.civicsignal.reportservice.repository.AttachmentRepository;
import ma.civicsignal.reportservice.service.WorkflowReportAccess.Grant;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.security.core.Authentication;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.web.multipart.MultipartFile;

public final class ReportPhotoStorage implements AutoCloseable {
    private static final Logger LOG = LoggerFactory.getLogger(ReportPhotoStorage.class);
    private static final String CACHE_CONTROL = "private, no-store";
    private static final Pattern OBJECT_NAME = Pattern.compile(
            "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\\.(jpg|png|webp)");

    private final MinioClient client;
    private final AttachmentRepository attachments;
    private final String bucket;
    private final Duration linkLifetime;
    private final Clock clock;

    ReportPhotoStorage(MinioClient client, AttachmentRepository attachments, String bucket,
                       Duration linkLifetime, Clock clock) {
        this.client = client;
        this.attachments = attachments;
        this.bucket = bucket;
        this.linkLifetime = linkLifetime;
        this.clock = clock;
    }

    /** Stages a batch for the submission use case. The caller persists the returned metadata. */
    public List<StoredPhoto> storeBatch(UUID reportId, List<? extends MultipartFile> photos) {
        Objects.requireNonNull(reportId, "reportId");
        if (photos == null || photos.isEmpty() || photos.size() > 5) {
            throw new PhotoStorageException(INVALID_PHOTO_COUNT, "Select one to five images");
        }
        var validated = photos.stream().map(PhotoValidator::validate).toList();
        var attempted = new ArrayList<StoredPhoto>(validated.size());
        for (var photo : validated) {
            String key = prefix(reportId) + UUID.randomUUID() + "." + photo.extension();
            var metadata = new StoredPhoto(key, photo.fileName(), photo.contentType(), photo.bytes().length);
            attempted.add(metadata);
            try (var body = new ByteArrayInputStream(photo.bytes())) {
                client.putObject(PutObjectArgs.builder().bucket(bucket).object(key)
                        .stream(body, metadata.sizeBytes(), -1).contentType(metadata.contentType())
                        .headers(Map.of("Cache-Control", CACHE_CONTROL, "Content-Disposition", "attachment"))
                        .build());
            } catch (Exception failure) {
                // A request can commit before its response is lost. Include the last attempted key.
                int cleanupFailures = removeObjects(attempted);
                LOG.warn("Report photo upload failed for report {}. Cleanup failures: {}", reportId, cleanupFailures);
                throw unavailable();
            }
        }
        return List.copyOf(attempted);
    }

    /** Compensates a failed submission transaction. Removal is idempotent for these generated keys. */
    public void discardBatch(UUID reportId, List<StoredPhoto> stagedPhotos) {
        Objects.requireNonNull(reportId, "reportId");
        var copies = List.copyOf(stagedPhotos);
        for (var photo : copies) {
            if (!belongsToReport(reportId, photo.objectKey())) {
                throw new IllegalArgumentException("Photo key does not belong to this report");
            }
        }
        int failures = removeObjects(copies);
        if (failures > 0) {
            LOG.warn("Report photo cleanup failed for {} object(s) in report {}", failures, reportId);
            throw unavailable();
        }
    }

    /** Issues a short-lived link only after checking the attachment and its report against the JWT subject. */
    public PhotoDownload issueCitizenDownload(Authentication authentication, UUID reportId, UUID attachmentId) {
        if (!(authentication instanceof JwtAuthenticationToken token) || !token.isAuthenticated()) {
            throw new PhotoStorageException(AUTHENTICATION_REQUIRED, "A valid access token is required");
        }
        if (token.getAuthorities().stream().noneMatch(authority -> "ROLE_CITIZEN".equals(authority.getAuthority()))) {
            throw new PhotoStorageException(FORBIDDEN, "Access is forbidden");
        }
        UUID ownerId;
        try {
            ownerId = UUID.fromString(token.getToken().getSubject());
        } catch (IllegalArgumentException | NullPointerException failure) {
            throw new PhotoStorageException(AUTHENTICATION_REQUIRED, "A valid access token is required");
        }
        String key = attachments.findOwnedObjectKey(attachmentId, reportId, ownerId)
                .filter(candidate -> belongsToReport(reportId, candidate))
                .orElseThrow(() -> new PhotoStorageException(ATTACHMENT_NOT_FOUND, "Attachment was not found"));
        return presign(reportId, key, linkLifetime);
    }

    public PhotoDownload issueStaffDownload(Grant grant, String key) {
        if (!belongsToReport(grant.reportId(), key)) {
            throw new PhotoStorageException(ATTACHMENT_NOT_FOUND, "Attachment was not found");
        }
        return presign(grant.reportId(), key, Duration.ofMinutes(1));
    }

    private PhotoDownload presign(UUID reportId, String key, Duration lifetime) {
        Instant expiry = clock.instant().truncatedTo(ChronoUnit.SECONDS).plus(lifetime);
        try {
            String url = client.getPresignedObjectUrl(GetPresignedObjectUrlArgs.builder()
                    .method(Method.GET).bucket(bucket).object(key)
                    .expiry(Math.toIntExact(lifetime.toSeconds()))
                    .extraQueryParams(Map.of("response-cache-control", CACHE_CONTROL,
                            "response-content-disposition", "attachment"))
                    .build());
            return new PhotoDownload(URI.create(url), expiry);
        } catch (Exception failure) {
            LOG.warn("Report photo signing failed for report {}", reportId);
            throw unavailable();
        }
    }

    private int removeObjects(List<StoredPhoto> photos) {
        int failures = 0;
        for (var photo : photos) {
            try {
                client.removeObject(RemoveObjectArgs.builder().bucket(bucket).object(photo.objectKey()).build());
            } catch (Exception failure) {
                failures++;
            }
        }
        return failures;
    }

    private static boolean belongsToReport(UUID reportId, String key) {
        String prefix = prefix(reportId);
        return key != null && key.startsWith(prefix) && OBJECT_NAME.matcher(key.substring(prefix.length())).matches();
    }

    private static String prefix(UUID reportId) {
        return "reports/" + reportId + "/";
    }

    private static PhotoStorageException unavailable() {
        return new PhotoStorageException(STORAGE_UNAVAILABLE, "Report photo storage is temporarily unavailable");
    }

    @Override
    public void close() throws Exception {
        client.close();
    }

    public record StoredPhoto(String objectKey, String fileName, String contentType, long sizeBytes) {
    }

    public record PhotoDownload(URI downloadUrl, Instant expiresAt) {
        @Override
        public String toString() {
            return "PhotoDownload[expiresAt=" + expiresAt + "]";
        }
    }
}
