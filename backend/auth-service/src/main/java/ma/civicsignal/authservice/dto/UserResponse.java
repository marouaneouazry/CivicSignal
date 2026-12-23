package ma.civicsignal.authservice.dto;

import java.time.Instant;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.authservice.entity.RoleName;

public record UserResponse(
        UUID id, String email, String firstName, String lastName,
        String phone, boolean enabled, List<RoleName> roles,
        UUID departmentId, Instant createdAt) {
    public UserResponse(UUID id, String email, String firstName, String lastName,
                        String phone, boolean enabled, List<RoleName> roles) {
        this(id, email, firstName, lastName, phone, enabled, roles, null, null);
    }
}
