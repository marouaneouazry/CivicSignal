package ma.civicsignal.reportservice.controller;

import com.fasterxml.jackson.annotation.JsonInclude;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import ma.civicsignal.reportservice.exception.ReportFailure;
import ma.civicsignal.reportservice.repository.AttachmentRepository;
import ma.civicsignal.reportservice.repository.ReportRepository;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * Internal PostGIS duplicate-candidate endpoint authorized strictly for the AI workload (scope=reports:nearby).
 * Keeps precise coordinates and citizen identities strictly local (never included in response DTOs).
 */
@RestController
@ConditionalOnProperty(name = "civicsignal.ai-nearby.enabled", havingValue = "true")
public class NearbyCandidateController {
    private static final double MIN_RADIUS_METERS = 1.0;
    private static final double MAX_RADIUS_METERS = 5000.0;
    private static final int MAX_LIMIT = 50;
    private static final Duration MAX_WINDOW = Duration.ofDays(365);

    private final ReportRepository reports;
    private final AttachmentRepository attachments;

    public NearbyCandidateController(ReportRepository reports, AttachmentRepository attachments) {
        this.reports = reports;
        this.attachments = attachments;
    }

    @JsonInclude(JsonInclude.Include.NON_NULL)
    public record NearbyCandidate(
            UUID reportId,
            double distanceMeters,
            Instant createdAt,
            String status,
            String categoryCode,
            String citizenCategoryCode,
            String description,
            List<String> imageKeys,
            String embeddingRef,
            boolean externalProcessingApproved,
            String externalApprovalBasis) {}

    @Transactional(readOnly = true)
    @GetMapping("/reports/nearby")
    public ResponseEntity<List<NearbyCandidate>> findNearby(
            @RequestParam double latitude,
            @RequestParam double longitude,
            @RequestParam(defaultValue = "100") double radiusMeters,
            @RequestParam Instant from,
            @RequestParam Instant to,
            @RequestParam(required = false) UUID excludeReportId,
            @RequestParam(defaultValue = "20") int limit) {
        if (!Double.isFinite(latitude) || latitude < -90.0 || latitude > 90.0
                || !Double.isFinite(longitude) || longitude < -180.0 || longitude > 180.0
                || !Double.isFinite(radiusMeters) || radiusMeters < MIN_RADIUS_METERS || radiusMeters > MAX_RADIUS_METERS
                || from == null || to == null || to.isBefore(from)
                || Duration.between(from, to).compareTo(MAX_WINDOW) > 0
                || limit < 1 || limit > MAX_LIMIT) {
            throw new ReportFailure(ReportFailure.Reason.INVALID_QUERY);
        }

        var rows = reports.findDuplicateCandidates(latitude, longitude, radiusMeters, from, to, excludeReportId, limit);
        if (rows.isEmpty()) {
            return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(List.of());
        }

        var ids = rows.stream().map(ReportRepository.DuplicateCandidateRow::getReportId).toList();
        Map<UUID, List<String>> keysByReport = new LinkedHashMap<>();
        for (var att : attachments.findObjectKeysByReportIds(ids)) {
            keysByReport.computeIfAbsent(att.getReportId(), k -> new ArrayList<>()).add(att.getObjectKey());
        }

        var candidates = rows.stream().map(row -> new NearbyCandidate(
                row.getReportId(),
                Math.max(0.0, row.getDistanceMeters()),
                row.getCreatedAt(),
                row.getStatus(),
                row.getCategoryCode(),
                row.getCitizenCategoryCode(),
                row.getDescription(),
                List.copyOf(keysByReport.getOrDefault(row.getReportId(), List.of())),
                row.getEmbeddingRef(),
                row.getExternalProcessingApproved(),
                row.getExternalApprovalBasis()
        )).toList();

        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(candidates);
    }
}
