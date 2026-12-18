package ma.civicsignal.reportservice.service;

import static ma.civicsignal.reportservice.exception.ReportFailure.Reason.*;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.reportservice.dto.CategoryCatalog.*;
import ma.civicsignal.reportservice.exception.ReportFailure;
import ma.civicsignal.reportservice.repository.CategoryRepository;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class CategoryAdministration {
    private static final List<Write> STARTER = List.of(
            new Write("POTHOLE", "Nid-de-poule", true),
            new Write("WASTE", "Déchets et dépôts sauvages", true),
            new Write("STREETLIGHT", "Éclairage public", true));

    private final CategoryRepository categories;
    private final JdbcTemplate db;

    public CategoryAdministration(CategoryRepository categories, JdbcTemplate db) {
        this.categories = categories;
        this.db = db;
    }

    @Transactional(readOnly = true)
    public Page list(int page, int size) {
        if (page < 0 || size < 1 || size > 100 || (long) page * size > Integer.MAX_VALUE) {
            throw new ReportFailure(INVALID_QUERY);
        }
        var entries = categories.findAll(PageRequest.of(page, size, Sort.by("code")));
        return new Page(entries.map(View::from).getContent(), page, size,
                entries.getTotalElements(), entries.getTotalPages());
    }

    @Transactional
    public View create(UUID actor, Write input) {
        var inserted = insert(input);
        if (inserted.isEmpty()) {
            throw new ReportFailure(CATEGORY_CODE_CONFLICT);
        }
        var result = inserted.getFirst();
        audit(actor, "CREATE", null, result);
        return result;
    }

    @Transactional
    public View update(UUID actor, UUID id, Write input) {
        var existing = db.query("""
                SELECT id, code, label, active FROM report.categories WHERE id = ? FOR UPDATE
                """, this::read, id);
        if (existing.isEmpty()) {
            throw new ReportFailure(CATEGORY_NOT_FOUND);
        }
        var previous = existing.getFirst();
        if (!previous.code().equals(input.code())) {
            throw new ReportFailure(CATEGORY_CODE_IMMUTABLE);
        }
        var updated = new View(id, previous.code(), input.label(), input.active());
        if (!previous.equals(updated)) {
            db.update("UPDATE report.categories SET label = ?, active = ? WHERE id = ?",
                    updated.label(), updated.active(), id);
            audit(actor, "UPDATE", previous, updated);
        }
        return updated;
    }

    @Transactional
    public ImportResult importStarter(UUID actor) {
        int created = 0;
        for (var input : STARTER) {
            var inserted = insert(input);
            if (!inserted.isEmpty()) {
                audit(actor, "IMPORT", null, inserted.getFirst());
                created++;
            }
        }
        return new ImportResult(created, STARTER.size() - created);
    }

    private List<View> insert(Write input) {
        return db.query("""
                INSERT INTO report.categories (code, label, active) VALUES (?, ?, ?)
                ON CONFLICT (code) DO NOTHING
                RETURNING id, code, label, active
                """, this::read, input.code(), input.label(), input.active());
    }

    private View read(ResultSet rows, int index) throws SQLException {
        return new View(rows.getObject("id", UUID.class), rows.getString("code"),
                rows.getString("label"), rows.getBoolean("active"));
    }

    private void audit(UUID actor, String operation, View before, View after) {
        db.update("""
                INSERT INTO report.category_audit
                (category_id, actor_id, operation, previous_label, previous_active, label, active)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """, after.id(), actor, operation, before == null ? null : before.label(),
                before == null ? null : before.active(), after.label(), after.active());
    }
}
