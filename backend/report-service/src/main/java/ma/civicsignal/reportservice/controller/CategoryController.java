package ma.civicsignal.reportservice.controller;

import java.util.List;
import java.util.UUID;
import ma.civicsignal.reportservice.repository.CategoryRepository;
import org.springframework.data.domain.Sort;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/** Approved active category catalog; available to authenticated citizens and staff. */
@RestController
public class CategoryController {
    private final CategoryRepository categories;
    public CategoryController(CategoryRepository categories) { this.categories = categories; }
    public record CategoryView(UUID id, String code, String label, boolean active) {}
    @Transactional(readOnly = true)
    @GetMapping("/categories")
    public List<CategoryView> list() {
        return categories.findAll(Sort.by("code")).stream().filter(c -> c.isActive())
                .map(c -> new CategoryView(c.getId(), c.getCode(), c.getLabel(), true)).toList();
    }
}
