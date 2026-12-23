package ma.civicsignal.reportservice.entity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.EnumType;
import jakarta.persistence.Enumerated;
import jakarta.persistence.FetchType;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.ManyToOne;
import jakarta.persistence.Table;
import java.time.Instant;
import java.util.UUID;
import org.hibernate.annotations.CreationTimestamp;
import org.hibernate.annotations.UpdateTimestamp;

@Entity
@Table(name = "reports")
public class Report {
    public enum Status {
        SUBMITTED, UNDER_ANALYSIS, AWAITING_VALIDATION, ASSIGNED, IN_PROGRESS, RESOLVED, REJECTED
    }

    public enum Severity {
        LOW, MEDIUM, HIGH, CRITICAL
    }

    public enum Priority {
        P1, P2, P3, P4
    }

    public enum CitizenCategoryProvenance {
        CITIZEN_SUBMITTED,
        CITIZEN_UNSELECTED,
        RECOVERED_FROM_OUTBOX,
        RECOVERED_UNVALIDATED_ROW,
        UNKNOWN_HISTORICAL
    }

    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private UUID id;

    @Column(name = "user_id", nullable = false, updatable = false)
    private UUID ownerId;

    @Column(nullable = false, length = 1000)
    private String description;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "category_code")
    private Category category;

    @Column(name = "citizen_category_code", length = 64, updatable = false)
    private String citizenCategoryCode;

    @Enumerated(EnumType.STRING)
    @Column(name = "citizen_category_provenance", nullable = false, length = 32, updatable = false)
    private CitizenCategoryProvenance citizenCategoryProvenance = CitizenCategoryProvenance.UNKNOWN_HISTORICAL;

    @Column(nullable = false)
    private double latitude;

    @Column(nullable = false)
    private double longitude;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, length = 24)
    private Status status = Status.SUBMITTED;

    @Enumerated(EnumType.STRING)
    @Column(length = 8)
    private Severity severity;

    @Enumerated(EnumType.STRING)
    @Column(length = 2)
    private Priority priority;

    @Column(name = "embedding_ref", columnDefinition = "text")
    private String embeddingRef;

    @Column(name = "external_ai_consent", nullable = false, updatable = false)
    private boolean externalAiConsent = false;

    @Column(name = "external_ai_consent_basis", length = 48, updatable = false)
    private String externalAiConsentBasis;

    @CreationTimestamp
    @Column(nullable = false, updatable = false)
    private Instant createdAt;

    @UpdateTimestamp
    @Column(nullable = false)
    private Instant updatedAt;

    protected Report() {
    }

    public Report(UUID ownerId, String description, Category category, double latitude, double longitude) {
        this(ownerId, description, category, latitude, longitude, false, null);
    }

    public Report(UUID ownerId, String description, Category category, double latitude, double longitude,
                  boolean externalAiConsent, String externalAiConsentBasis) {
        this.ownerId = ownerId;
        this.description = description;
        this.category = category;
        this.citizenCategoryCode = category == null ? null : category.getCode();
        this.citizenCategoryProvenance = category == null
                ? CitizenCategoryProvenance.CITIZEN_UNSELECTED
                : CitizenCategoryProvenance.CITIZEN_SUBMITTED;
        this.latitude = latitude;
        this.longitude = longitude;
        this.externalAiConsent = externalAiConsent;
        this.externalAiConsentBasis = externalAiConsent ? externalAiConsentBasis : null;
    }

    public UUID getId() {
        return id;
    }

    public UUID getOwnerId() {
        return ownerId;
    }

    public String getDescription() {
        return description;
    }

    public double getLatitude() {
        return latitude;
    }

    public double getLongitude() {
        return longitude;
    }

    public Category getCategory() {
        return category;
    }

    public String getCitizenCategoryCode() {
        return citizenCategoryCode;
    }

    public CitizenCategoryProvenance getCitizenCategoryProvenance() {
        return citizenCategoryProvenance;
    }

    public Severity getSeverity() {
        return severity;
    }

    public Priority getPriority() {
        return priority;
    }

    public Status getStatus() {
        return status;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }

    public Instant getUpdatedAt() {
        return updatedAt;
    }

    public boolean isExternalAiConsent() {
        return externalAiConsent;
    }

    public String getExternalAiConsentBasis() {
        return externalAiConsentBasis;
    }
}
