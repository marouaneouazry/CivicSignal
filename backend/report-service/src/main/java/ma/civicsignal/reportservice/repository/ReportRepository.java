package ma.civicsignal.reportservice.repository;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import ma.civicsignal.reportservice.entity.Report;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.EntityGraph;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;

public interface ReportRepository extends JpaRepository<Report, UUID> {
    Optional<Report> findByIdAndOwnerId(UUID id, UUID ownerId);

    @EntityGraph(attributePaths = "category")
    Page<Report> findByOwnerId(UUID ownerId, Pageable page);

    @EntityGraph(attributePaths = "category")
    Page<Report> findByOwnerIdAndStatus(UUID ownerId, Report.Status status, Pageable page);

    // Internal candidate lookup. Callers must validate inputs and authorize access before use.
    @Query(value = """
            SELECT r.id AS "reportId", r.created_at AS "createdAt", r.embedding_ref AS "embeddingRef",
                   public.ST_Distance(r.location, anchor.point) AS "distanceMeters"
            FROM report.reports r
            CROSS JOIN (
                SELECT CAST(public.ST_SetSRID(public.ST_MakePoint(:longitude, :latitude), 4326)
                            AS public.geography) AS point
            ) anchor
            WHERE public.ST_DWithin(r.location, anchor.point, :radiusMeters)
              AND r.created_at >= :from AND r.created_at < :to AND r.id IS DISTINCT FROM :excludeId
            ORDER BY "distanceMeters", r.id
            LIMIT :limit
            """, nativeQuery = true)
    List<NearbyReport> findNearby(double latitude, double longitude, double radiusMeters, Instant from, Instant to,
                                  UUID excludeId, int limit);

    // Internal spatial primitive. This query alone grants no access to its results.
    @Query(value = """
            SELECT r.*
            FROM report.reports r
            WHERE public.ST_Intersects(CAST(r.location AS public.geometry),
                                       public.ST_MakeEnvelope(:west, :south, :east, :north, 4326))
            ORDER BY r.created_at DESC, r.id
            LIMIT :limit
            """, nativeQuery = true)
    List<Report> findWithinBounds(double west, double south, double east, double north, int limit);

    @Query(value = """
            SELECT r.id AS "reportId", r.latitude AS latitude, r.longitude AS longitude,
                   r.citizen_category_code AS "categoryCode"
            FROM report.reports r
            WHERE public.ST_Intersects(CAST(r.location AS public.geometry),
                                       public.ST_MakeEnvelope(:west, :south, :east, :north, 4326))
              AND (CAST(:from AS timestamptz) IS NULL OR r.created_at >= :from)
              AND (CAST(:until AS timestamptz) IS NULL OR r.created_at < :until)
            ORDER BY r.created_at DESC, r.id
            LIMIT :limit
            """, nativeQuery = true)
    List<MapPosition> findMapPositions(double west, double south, double east, double north,
                                       Instant from, Instant until, int limit);

    interface MapPosition {
        UUID getReportId();
        double getLatitude();
        double getLongitude();
        String getCategoryCode();
    }

    // Internal duplicate candidate lookup using PostGIS GiST spatial index (reports_location_gist).
    // Excludes self, REJECTED, and ordinarily RESOLVED reports; keeps category disagreements eligible;
    // omits precise coordinates and citizen identities (user_id).
    @Query(value = """
            SELECT r.id AS "reportId",
                   r.created_at AS "createdAt",
                   r.embedding_ref AS "embeddingRef",
                   r.status AS "status",
                   r.category_code AS "categoryCode",
                   r.citizen_category_code AS "citizenCategoryCode",
                   r.description AS "description",
                   r.external_ai_consent AS "externalProcessingApproved",
                   r.external_ai_consent_basis AS "externalApprovalBasis",
                   public.ST_Distance(r.location, anchor.point) AS "distanceMeters"
            FROM report.reports r
            CROSS JOIN (
                SELECT CAST(public.ST_SetSRID(public.ST_MakePoint(:longitude, :latitude), 4326)
                            AS public.geography) AS point
            ) anchor
            WHERE public.ST_DWithin(r.location, anchor.point, :radiusMeters)
              AND r.created_at >= :from AND r.created_at <= :to
              AND r.id IS DISTINCT FROM :excludeId
              AND r.status NOT IN ('REJECTED', 'RESOLVED')
            ORDER BY "distanceMeters", r.created_at DESC, r.id
            LIMIT :limit
            """, nativeQuery = true)
    List<DuplicateCandidateRow> findDuplicateCandidates(double latitude, double longitude, double radiusMeters,
                                                        Instant from, Instant to, UUID excludeId, int limit);

    interface NearbyReport {
        UUID getReportId();

        double getDistanceMeters();

        Instant getCreatedAt();

        String getEmbeddingRef();
    }

    interface DuplicateCandidateRow {
        UUID getReportId();

        double getDistanceMeters();

        Instant getCreatedAt();

        String getStatus();

        String getCategoryCode();

        String getCitizenCategoryCode();

        String getDescription();

        String getEmbeddingRef();

        boolean getExternalProcessingApproved();

        String getExternalApprovalBasis();
    }
}
