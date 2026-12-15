package ma.civicsignal.reportservice.repository;

import java.util.UUID;
import ma.civicsignal.reportservice.entity.Attachment;
import org.springframework.data.jpa.repository.JpaRepository;

public interface AttachmentRepository extends JpaRepository<Attachment, UUID> {
}
