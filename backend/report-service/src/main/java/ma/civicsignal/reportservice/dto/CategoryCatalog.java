package ma.civicsignal.reportservice.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.reportservice.entity.Category;

public final class CategoryCatalog {
    private CategoryCatalog() {
    }

    public record View(UUID id, String code, String label, boolean active) {
        public static View from(Category category) {
            return new View(category.getId(), category.getCode(), category.getLabel(), category.isActive());
        }
    }

    public record Write(
            @NotBlank @Pattern(regexp = "[A-Z][A-Z0-9_]{0,63}") String code,
            @NotBlank @Size(max = 150) String label,
            @NotNull Boolean active) {
        public Write {
            label = label == null ? null : label.strip();
        }
    }

    public record Page(List<View> items, int page, int size, long totalItems, int totalPages) {
    }

    public record ImportResult(int created, int existing) {
    }
}
