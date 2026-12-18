package ma.civicsignal.authservice.dto;

import jakarta.validation.constraints.AssertTrue;
import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.authservice.entity.Account;
import ma.civicsignal.authservice.entity.Role;
import ma.civicsignal.authservice.entity.RoleName;

public final class StaffDirectory {
    private StaffDirectory() {
    }

    public record Page<T>(List<T> items, int page, int size, long totalItems, int totalPages) {
    }

    public record Staff(UUID id, String email, String firstName, String lastName, String phone,
                        boolean enabled, List<RoleName> roles, UUID departmentId) {
        public static Staff from(Account account) {
            return new Staff(account.getId(), account.getEmail(), account.getFirstName(), account.getLastName(),
                    account.getPhone(), account.isEnabled(),
                    account.getRoles().stream().map(Role::getName).sorted().toList(), account.getDepartmentId());
        }
    }

    public record Profile(
            @NotBlank @Size(max = 100) String firstName,
            @NotBlank @Size(max = 100) String lastName,
            @Size(max = 32) @Pattern(regexp = "\\+?[0-9][0-9 .()-]*") String phone,
            @NotNull Boolean enabled) {
        public Profile {
            firstName = trim(firstName);
            lastName = trim(lastName);
            phone = phone == null || phone.isBlank() ? null : phone.strip();
        }
    }

    public record Roles(@NotNull @Size(min = 1, max = 1) List<@NotNull RoleName> roles) {
    }

    public record Department(@NotNull UUID departmentId) {
    }

    public record Invite(@NotBlank @Email @Size(max = 254) String email, @NotNull RoleName role) {
        public Invite {
            email = AuthInput.normalizeEmail(email);
        }
    }

    public enum State { PENDING, EXPIRED, REVOKED, ACCEPTED }

    public record Invitation(UUID id, String email, RoleName role, Instant issuedAt, Instant expiresAt, State state) {
    }

    public record Issued(Invitation invitation, String token) {
        @Override
        public String toString() {
            return "IssuedInvitation[redacted]";
        }
    }

    public record Accept(
            @Size(max = 128) String token,
            @NotBlank @Size(min = 12, max = 72) String password,
            @NotBlank @Size(max = 100) String firstName,
            @NotBlank @Size(max = 100) String lastName,
            @Size(max = 32) @Pattern(regexp = "\\+?[0-9][0-9 .()-]*") String phone) {
        public Accept {
            firstName = trim(firstName);
            lastName = trim(lastName);
            phone = phone == null || phone.isBlank() ? null : phone.strip();
        }

        @AssertTrue(message = "Password must be at most 72 UTF-8 bytes and contain no NUL characters")
        public boolean isPasswordLengthValid() {
            return AuthInput.validPasswordBytes(password);
        }

        @Override
        public String toString() {
            return "AcceptInvitation[redacted]";
        }
    }

    private static String trim(String text) {
        return text == null ? null : text.strip();
    }
}
