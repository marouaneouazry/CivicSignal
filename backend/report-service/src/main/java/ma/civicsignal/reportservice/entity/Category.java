package ma.civicsignal.reportservice.entity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.util.UUID;

@Entity
@Table(name = "categories")
public class Category {
    @Id
    @Column(length = 64)
    private String code;

    @Column(nullable = false, unique = true, updatable = false)
    private UUID id;

    @Column(nullable = false, length = 150)
    private String label;

    @Column(nullable = false)
    private boolean active;

    protected Category() {
    }

    public Category(String code, String label, boolean active) {
        this.code = code;
        this.id = UUID.randomUUID();
        this.label = label;
        this.active = active;
    }

    public String getCode() {
        return code;
    }

    public UUID getId() {
        return id;
    }

    public String getLabel() {
        return label;
    }

    public boolean isActive() {
        return active;
    }
}
