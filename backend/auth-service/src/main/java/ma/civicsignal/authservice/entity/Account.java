package ma.civicsignal.authservice.entity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.JoinTable;
import jakarta.persistence.ManyToMany;
import jakarta.persistence.Table;
import java.time.Instant;
import java.util.HashSet;
import java.util.Set;
import java.util.UUID;
import org.hibernate.annotations.CreationTimestamp;
import org.hibernate.annotations.UpdateTimestamp;

@Entity
@Table(name = "users")
public class Account {
    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private UUID id;

    @Column(nullable = false, length = 254)
    private String email;

    @Column(name = "password_hash", nullable = false, length = 60)
    private String passwordHash;

    @Column(name = "first_name", nullable = false, length = 100)
    private String firstName;

    @Column(name = "last_name", nullable = false, length = 100)
    private String lastName;

    @Column(length = 32)
    private String phone;

    @Column(name = "department_id")
    private UUID departmentId;

    @Column(nullable = false)
    private boolean enabled = true;

    @CreationTimestamp
    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt;

    @UpdateTimestamp
    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    @ManyToMany
    @JoinTable(name = "user_roles",
            joinColumns = @JoinColumn(name = "user_id"),
            inverseJoinColumns = @JoinColumn(name = "role_id"))
    private Set<Role> roles = new HashSet<>();

    protected Account() {
    }

    public Account(String email, String passwordHash, String firstName, String lastName, Set<Role> roles) {
        this(email, passwordHash, firstName, lastName, null, roles);
    }

    public Account(String email, String passwordHash, String firstName, String lastName, String phone, Set<Role> roles) {
        this.email = email;
        this.passwordHash = passwordHash;
        this.firstName = firstName;
        this.lastName = lastName;
        this.phone = phone;
        this.roles.addAll(roles);
    }

    public static Account pendingStaff(String email, String passwordHash, String firstName,
                                       String lastName, String phone, Role role) {
        var account = new Account(email, passwordHash, firstName, lastName, phone, Set.of(role));
        account.enabled = false;
        return account;
    }

    public boolean updateProfile(String firstName, String lastName, String phone) {
        if (this.firstName.equals(firstName) && this.lastName.equals(lastName)
                && java.util.Objects.equals(this.phone, phone)) {
            return false;
        }
        this.firstName = firstName;
        this.lastName = lastName;
        this.phone = phone;
        return true;
    }

    public void updateEligibility(Role role, UUID departmentId, boolean enabled) {
        if (!roles.contains(role)) {
            roles.clear();
            roles.add(role);
        }
        this.departmentId = departmentId;
        this.enabled = enabled;
    }

    public void updatePasswordHash(String passwordHash) {
        this.passwordHash = passwordHash;
    }

    public UUID getId() {
        return id;
    }

    public String getEmail() {
        return email;
    }

    public String getPasswordHash() {
        return passwordHash;
    }

    public String getFirstName() {
        return firstName;
    }

    public String getLastName() {
        return lastName;
    }

    public String getPhone() {
        return phone;
    }

    public UUID getDepartmentId() {
        return departmentId;
    }

    public boolean isEnabled() {
        return enabled;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }

    public Set<Role> getRoles() {
        return Set.copyOf(roles);
    }
}
