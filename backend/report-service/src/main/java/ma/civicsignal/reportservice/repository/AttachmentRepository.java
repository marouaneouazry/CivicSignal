package ma.civicsignal.reportservice.repository;

import java.util.List;
import java.util.Optional;
import java.util.UUID;
import ma.civicsignal.reportservice.entity.Attachment;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;

public interface AttachmentRepository extends JpaRepository<Attachment, UUID> {
    @Query("""
            SELECT a.objectKey FROM Attachment a
            WHERE a.id = :attachmentId AND a.report.id = :reportId AND a.report.ownerId = :ownerId
            """)
    Optional<String> findOwnedObjectKey(UUID attachmentId, UUID reportId, UUID ownerId);

    List<Attachment> findByReportIdOrderByUploadedAtAscIdAsc(UUID reportId);
}
