package ma.civicsignal.authservice.dto;

import jakarta.validation.constraints.AssertTrue;
import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

public final class AccountDtos {
    private AccountDtos() {
    }

    public record ProfileUpdateRequest(
            @NotBlank @Size(max = 100) String firstName,
            @NotBlank @Size(max = 100) String lastName,
            @Size(max = 32) @Pattern(regexp = "\\+?[0-9][0-9 .()-]*") String phone) {
        public ProfileUpdateRequest {
            firstName = firstName == null ? null : firstName.strip();
            lastName = lastName == null ? null : lastName.strip();
            phone = phone == null || phone.isBlank() ? null : phone.strip();
        }
    }

    public record ChangePasswordRequest(
            @NotBlank String currentPassword,
            @NotBlank @Size(min = 12, max = 72) String newPassword) {
        @AssertTrue(message = "Password must be at most 72 UTF-8 bytes and contain no NUL characters")
        public boolean isNewPasswordLengthValid() {
            return AuthInput.validPasswordBytes(newPassword);
        }

        @Override
        public String toString() {
            return "ChangePasswordRequest[redacted]";
        }
    }

    public record PasswordResetRequest(
            @NotBlank @Email @Size(max = 254) String email) {
        public PasswordResetRequest {
            email = AuthInput.normalizeEmail(email);
        }

        @Override
        public String toString() {
            return "PasswordResetRequest[redacted]";
        }
    }

    public record PasswordResetValidateRequest(@NotBlank String token) {
        public PasswordResetValidateRequest {
            token = token == null ? null : token.strip();
        }

        @Override
        public String toString() {
            return "PasswordResetValidateRequest[redacted]";
        }
    }

    public record PasswordResetConfirmRequest(
            @NotBlank String token,
            @NotBlank @Size(min = 12, max = 72) String newPassword) {
        public PasswordResetConfirmRequest {
            token = token == null ? null : token.strip();
        }

        @AssertTrue(message = "Password must be at most 72 UTF-8 bytes and contain no NUL characters")
        public boolean isNewPasswordLengthValid() {
            return AuthInput.validPasswordBytes(newPassword);
        }

        @Override
        public String toString() {
            return "PasswordResetConfirmRequest[redacted]";
        }
    }

    public record PasswordResetRequestedResponse(String message) {
    }

    public record PasswordResetValidationResponse(boolean valid, String loginTarget) {
    }

    public record PasswordResetConfirmedResponse(String loginTarget) {
    }
}
