package ma.civicsignal.reportservice.controller;

import jakarta.validation.Valid;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.reportservice.dto.CategoryCatalog.*;
import ma.civicsignal.reportservice.repository.CategoryRepository;
import ma.civicsignal.reportservice.service.CategoryAdminAccess;
import ma.civicsignal.reportservice.service.CategoryAdministration;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class CategoryController {
    private final CategoryRepository categories;
    private final CategoryAdministration administration;
    private final CategoryAdminAccess access;

    public CategoryController(CategoryRepository categories, CategoryAdministration administration,
                              CategoryAdminAccess access) {
        this.categories = categories;
        this.administration = administration;
        this.access = access;
    }

    @Transactional(readOnly = true)
    @GetMapping("/categories")
    public List<View> list() {
        return categories.findByActiveTrueOrderByCodeAsc().stream().map(View::from).toList();
    }

    @GetMapping("/categories/admin")
    public ResponseEntity<Page> administration(JwtAuthenticationToken caller,
            @RequestParam(defaultValue = "0") int page, @RequestParam(defaultValue = "20") int size) {
        access.requireAdmin(caller);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(administration.list(page, size));
    }

    @PostMapping("/categories")
    public ResponseEntity<View> create(JwtAuthenticationToken caller, @Valid @RequestBody Write input) {
        return ResponseEntity.status(HttpStatus.CREATED).cacheControl(CacheControl.noStore())
                .body(administration.create(access.requireAdmin(caller), input));
    }

    @PutMapping("/categories/{id}")
    public ResponseEntity<View> update(JwtAuthenticationToken caller, @PathVariable UUID id,
                                        @Valid @RequestBody Write input) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(administration.update(access.requireAdmin(caller), id, input));
    }

    @PostMapping("/categories/import")
    public ResponseEntity<ImportResult> importStarter(JwtAuthenticationToken caller) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(administration.importStarter(access.requireAdmin(caller)));
    }
}
