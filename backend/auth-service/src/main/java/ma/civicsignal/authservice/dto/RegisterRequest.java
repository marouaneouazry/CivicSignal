package ma.civicsignal.authservice.dto;

import jakarta.validation.constraints.AssertTrue;
import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

public record RegisterRequest(
        @NotBlank @Email @Size(max = 254) String email,
        @NotBlank @Size(min = 12, max = 72) String password,
        @NotBlank @Size(max = 100) String firstName,
        @NotBlank @Size(max = 100) String lastName,
        @Size(max = 32) @Pattern(regexp = "\\+?[0-9][0-9 .()-]*") String phone) {

    public RegisterRequest {
        email = AuthInput.normalizeEmail(email);
        firstName = firstName == null ? null : firstName.strip();
        lastName = lastName == null ? null : lastName.strip();
        phone = phone == null || phone.isBlank() ? null : phone.strip();
    }

    @AssertTrue(message = "Password must be at most 72 UTF-8 bytes and contain no NUL characters")
    public boolean isPasswordLengthValid() {
        return AuthInput.validPasswordBytes(password);
    }

    @Override
    public String toString() {
        return "RegisterRequest[redacted]";
    }
}
