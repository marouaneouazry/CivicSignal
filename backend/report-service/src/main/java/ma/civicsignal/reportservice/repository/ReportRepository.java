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

    // Internal spatial primitive. The future map API must apply caller scope in SQL before limiting results.
    @Query(value = """
            SELECT r.*
            FROM report.reports r
            WHERE public.ST_Intersects(CAST(r.location AS public.geometry),
                                       public.ST_MakeEnvelope(:west, :south, :east, :north, 4326))
            ORDER BY r.created_at DESC, r.id
            LIMIT :limit
            """, nativeQuery = true)
    List<Report> findWithinBounds(double west, double south, double east, double north, int limit);

    interface NearbyReport {
        UUID getReportId();

        double getDistanceMeters();

        Instant getCreatedAt();

        String getEmbeddingRef();
    }
}
