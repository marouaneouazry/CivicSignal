package ma.civicsignal.authservice.dto;

import jakarta.validation.constraints.AssertTrue;
import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record Credentials(
        @NotBlank @Email @Size(max = 254) String email,
        @NotBlank @Size(max = 72) String password) {

    public Credentials {
        email = AuthInput.normalizeEmail(email);
    }

    @AssertTrue(message = "Password must be at most 72 UTF-8 bytes and contain no NUL characters")
    public boolean isPasswordLengthValid() {
        return AuthInput.validPasswordBytes(password);
    }

    @Override
    public String toString() {
        return "Credentials[redacted]";
    }
}
