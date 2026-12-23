package ma.civicsignal.workflowservice.service;

import static ma.civicsignal.workflowservice.dto.WorkflowDtos.*;
import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.*;
import static ma.civicsignal.workflowservice.service.WorkflowProblem.*;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.annotation.Isolation;
import tools.jackson.databind.json.JsonMapper;

@Service
public class WorkflowReviewService {
    private final JdbcTemplate db;
    private final JsonMapper json;
    private final WorkflowLifecycle lifecycle;
    private final StaffDirectory directory;
    private final EligibilityReservations eligibility;

    public WorkflowReviewService(JdbcTemplate db, JsonMapper json, WorkflowLifecycle lifecycle, StaffDirectory directory,
                                 EligibilityReservations eligibility) {
        this.db = db; this.json = json; this.lifecycle = lifecycle; this.directory = directory;
        this.eligibility = eligibility;
    }

    private record Principal(Actor actor, UUID department) { boolean admin() { return actor.role() == Role.ADMIN; } }
    private record Locked(UUID id, UUID reportId, Status status, UUID validatedBy, String category, Severity severity, Priority priority) {}

    private Principal principal(Jwt jwt, Role... allowed) {
        if (jwt == null) throw denied();
        var id = UUID.fromString(jwt.getSubject());
        var staff = directory.lookup(id);
        if (staff == null || !staff.enabled()) throw denied();
        var roles = jwt.getClaimAsStringList("roles");
        if (roles == null) throw denied();
        for (Role role : allowed) {
            if (roles.contains(role.name()) && staff.roles().contains(role.name())) {
                if (role != Role.ADMIN && !activeDepartment(staff.departmentId())) throw denied();
                return new Principal(new Actor(role, id), staff.departmentId());
            }
        }
        throw denied();
    }

    private Principal mutationPrincipal(Jwt jwt, Role... allowed) {
        // Take the eligibility lock before live authorization and before any case row lock.
        eligibility.lock();
        var actor = principal(jwt, allowed);
        eligibility.assertStaffAvailable(actor.actor().id());
        return actor;
    }
    private boolean activeDepartment(UUID id) {
        return eligibility.activeDepartment(id);
    }
    private Locked lock(UUID id) {
        var found = db.query("""
                SELECT id, report_id, status, validated_by, category, severity, priority
                FROM workflow.workflow_cases WHERE id = ? FOR UPDATE
                """, (rs,n) -> new Locked(rs.getObject("id", UUID.class), rs.getObject("report_id", UUID.class),
                Status.valueOf(rs.getString("status")), rs.getObject("validated_by", UUID.class), rs.getString("category"),
                enumValue(Severity.class, rs.getString("severity")), enumValue(Priority.class, rs.getString("priority"))), id);
        if (found.isEmpty()) throw missing();
        return found.getFirst();
    }
    private Assignment current(UUID caseId) {
        return db.query("""
                SELECT a.*, c.report_id FROM workflow.assignments a JOIN workflow.workflow_cases c ON c.id = a.case_id
                WHERE a.case_id = ? AND a.ended_at IS NULL
                """, (rs,n) -> assignment(rs), caseId).stream().findFirst().orElse(null);
    }
    private void scope(Principal actor, Status status, Assignment a) {
        if (actor.admin()) return;
        if (actor.actor().role() == Role.AGENT) {
            if (a == null || !a.agentId().equals(actor.actor().id()) || !a.departmentId().equals(actor.department())) throw denied();
        } else if (a != null && !a.departmentId().equals(actor.department())) throw denied();
        else if (a == null && (status == Status.ASSIGNED || status == Status.IN_PROGRESS || status == Status.RESOLVED)) throw denied();
    }
    private static <E extends Enum<E>> E enumValue(Class<E> type, String value) { return value == null ? null : Enum.valueOf(type, value); }
    private Analysis analysis(UUID reportId) {
        var rows = db.queryForList("""
                SELECT body FROM workflow.analysis_inbox WHERE report_id = ?
                AND body::jsonb->>'eventType' = 'AIAnalysisCompleted' ORDER BY received_at DESC, event_id DESC LIMIT 1
                """, String.class, reportId);
        if (rows.isEmpty()) return null;
        var envelope = json.readTree(rows.getFirst());
        var data = envelope.path("data");
        var severityNode = data.has("predictedSeverity") && !data.get("predictedSeverity").isNull()
                ? data.get("predictedSeverity") : null;
        var citizenCat = data.hasNonNull("citizenCategoryCode") ? data.get("citizenCategoryCode").asText() : null;
        var disagreement = data.hasNonNull("categoryDisagreement") ? data.get("categoryDisagreement") : null;
        var sevAssessment = data.hasNonNull("severityAssessment") ? data.get("severityAssessment") : null;
        var costEstimate = data.hasNonNull("costEstimate") ? data.get("costEstimate") : null;
        Boolean reqManual = data.hasNonNull("requiresManualReview") ? data.get("requiresManualReview").asBoolean() : null;
        var reasons = data.hasNonNull("manualReviewReasons") ? data.get("manualReviewReasons") : null;
        var extMode = data.hasNonNull("externalProcessingMode") ? data.get("externalProcessingMode").asText() : null;
        return new Analysis(data.path("predictedCategory"), severityNode, data.path("similarReports"),
                data.path("modelVersion").asText(), envelope.path("occurredAt").asText(),
                citizenCat, disagreement, sevAssessment, costEstimate, reqManual, reasons, extMode);
    }
    private Case view(UUID caseId) {
        var rows = db.query("""
                SELECT id, report_id, category, severity, priority, status, validated_by, validated_at
                FROM workflow.workflow_cases WHERE id = ?
                """, (rs,n) -> new Case(rs.getObject("id", UUID.class), rs.getObject("report_id", UUID.class),
                rs.getString("category"), enumValue(Severity.class, rs.getString("severity")), enumValue(Priority.class, rs.getString("priority")),
                Status.valueOf(rs.getString("status")), null, rs.getObject("validated_by", UUID.class),
                rs.getObject("validated_at", OffsetDateTime.class)), caseId);
        if (rows.isEmpty()) throw missing();
        var c = rows.getFirst();
        return new Case(c.id(), c.reportId(), c.categoryCode(), c.severity(), c.priority(), c.status(), analysis(c.reportId()), c.validatedBy(), c.validatedAt());
    }

    @Transactional
    public Case requestManualReview(Jwt jwt, UUID id) {
        var actor = mutationPrincipal(jwt, Role.ADMIN, Role.MANAGER);
        var c = lock(id);
        scope(actor, c.status(), current(id));
        lifecycle.requestManualReview(c.reportId(), actor.actor());
        return view(id);
    }

    @Transactional
    public Case validate(Jwt jwt, UUID id, Validation input) {
        var actor = mutationPrincipal(jwt, Role.ADMIN, Role.MANAGER);
        if (input == null || input.decision() == null) throw invalid("Decision is required");
        String reason = text(input.reason(), 1000, false);
        var c = lock(id); scope(actor, c.status(), current(id));
        if (c.status() != Status.AWAITING_VALIDATION) throw conflict("Case is not awaiting validation");
        if (input.decision() == Decision.REJECT) {
            if (reason == null || input.categoryCode() != null || input.severity() != null || input.priority() != null)
                throw invalid("Rejection requires only a reason");
            var state = lifecycle.transition(c.reportId(), new Command(Trigger.REJECT, actor.actor(), null, reason));
            recordReview(c, state.revision(), input.decision(), c.category(), c.severity(), c.priority(), reason, actor);
            return view(id);
        }
        var ai = analysis(c.reportId());
        String aiCategory = (ai == null || ai.predictedCategory() == null || ai.predictedCategory().isNull())
                ? null : ai.predictedCategory().path("code").asText(null);
        if ("OTHER".equalsIgnoreCase(aiCategory)) {
            aiCategory = null;
        }
        String aiSeverity = (ai == null || ai.predictedSeverity() == null || ai.predictedSeverity().isNull())
                ? null : ai.predictedSeverity().path("level").asText(null);
        String category = input.categoryCode() != null ? text(input.categoryCode(), 64, true)
                : c.category() != null ? c.category() : aiCategory;
        Severity severity = input.severity() != null ? input.severity()
                : c.severity() != null ? c.severity() : enumValue(Severity.class, aiSeverity);
        if (category == null || severity == null) throw invalid("Category and severity are required for manual review");
        if (!directory.activeCategories(jwt.getTokenValue()).contains(category)) throw invalid("Category is not active");
        var rules = db.queryForList("SELECT base_priority FROM workflow.priority_rules WHERE category_code = ? AND severity = ?",
                String.class, category, severity.name());
        Priority base = PriorityPolicy.baseline(severity, rules.isEmpty() ? null : Priority.valueOf(rules.getFirst()));
        Priority priority = PriorityPolicy.resolve(base, input.priority(), reason);
        if (input.decision() == Decision.APPROVE && actor.actor().id().equals(c.validatedBy())
                && Objects.equals(category,c.category()) && severity == c.severity() && priority == c.priority()) {
            var reasons = db.query("SELECT reason FROM workflow.review_history WHERE case_id=? AND decision='APPROVE' ORDER BY revision DESC LIMIT 1",
                    (rs,n)->rs.getString(1), id);
            if (!reasons.isEmpty() && Objects.equals(reasons.getFirst(),reason)) return view(id);
        }
        db.update("UPDATE workflow.workflow_cases SET category = ?, severity = ?, priority = ? WHERE id = ?",
                category, severity.name(), priority.name(), id);
        long revision;
        if (input.decision() == Decision.CORRECT) {
            revision = lifecycle.transition(c.reportId(), new Command(Trigger.CORRECT, actor.actor(), null, reason)).revision();
        } else {
            lifecycle.recordValidation(c.reportId(), actor.actor());
            revision = db.queryForObject("""
                    UPDATE workflow.workflow_cases SET workflow_revision = workflow_revision + 1 WHERE id = ?
                    RETURNING workflow_revision
                    """, Long.class, id);
            event(c, revision, "ReportValidated", "workflow.validated", Map.of("reportId", c.reportId().toString(),
                    "category", category, "severity", severity.name(), "priority", priority.name(), "validatedBy", actor.actor().id().toString()));
        }
        recordReview(c, revision, input.decision(), category, severity, priority, reason, actor);
        return view(id);
    }

    @Transactional
    public Assignment assign(Jwt jwt, UUID id, AssignmentInput input) {
        var actor = mutationPrincipal(jwt, Role.ADMIN, Role.MANAGER);
        if (input == null || input.departmentId() == null || input.agentId() == null) throw invalid("Department and agent are required");
        if (!actor.admin() && !input.departmentId().equals(actor.department())) throw denied();
        if (!activeDepartment(input.departmentId())) throw invalid("Department is not active");
        eligibility.assertStaffAvailable(input.agentId());
        var target = directory.lookup(input.agentId());
        if (target == null || !target.enabled() || !target.roles().equals(Set.of("AGENT"))
                || !input.departmentId().equals(target.departmentId())) throw invalid("Agent is not active in the selected department");
        var c = lock(id); var prior = current(id); scope(actor, c.status(), prior);
        if (c.status() == Status.ASSIGNED && prior != null && prior.departmentId().equals(input.departmentId())
                && prior.agentId().equals(input.agentId()) && Objects.equals(prior.dueDate(), input.dueDate())) return prior;
        if (c.status() == Status.ASSIGNED && prior == null) throw conflict("Existing assignment requires reconciliation");
        if (c.validatedBy() == null || c.category() == null || c.severity() == null || c.priority() == null)
            throw conflict("Case must be validated before assignment");
        Trigger trigger = c.status() == Status.ASSIGNED ? Trigger.REASSIGN : Trigger.ASSIGN;
        var state = lifecycle.transition(c.reportId(), new Command(trigger, actor.actor(), input.agentId(), null));
        if (prior != null) db.update("UPDATE workflow.assignments SET ended_at = now() WHERE id = ?", prior.id());
        UUID assignment = UUID.randomUUID();
        db.update("""
                INSERT INTO workflow.assignments(id,case_id,department_id,agent_id,assigned_by,due_date)
                VALUES (?,?,?,?,?,?)
                """, assignment, id, input.departmentId(), input.agentId(), actor.actor().id(), input.dueDate());
        Map<String,Object> data = new LinkedHashMap<>();
        data.put("reportId", c.reportId().toString()); data.put("departmentId", input.departmentId().toString());
        data.put("agentId", input.agentId().toString()); data.put("dueDate", input.dueDate() == null ? null : input.dueDate().toString());
        event(c, state.revision(), "ReportAssigned", "workflow.assigned", data);
        return current(id);
    }

    @Transactional
    public Case status(Jwt jwt, UUID id, StatusChange input) {
        var actor = mutationPrincipal(jwt, Role.AGENT);
        if (input == null || input.status() == null) throw invalid("Status is required");
        var c = lock(id); scope(actor, c.status(), current(id));
        Trigger trigger = switch (input.status()) {
            case IN_PROGRESS -> Trigger.START;
            case RESOLVED -> Trigger.RESOLVE;
            default -> throw conflict("Requested status transition is not permitted");
        };
        lifecycle.transition(c.reportId(), new Command(trigger, actor.actor(), null, text(input.comment(), 1000, false)));
        return view(id);
    }

    @Transactional
    public Comment comment(Jwt jwt, UUID id, CommentInput input) {
        var actor = mutationPrincipal(jwt, Role.ADMIN, Role.MANAGER, Role.AGENT);
        String message = text(input == null ? null : input.message(), 1000, true);
        var c = lock(id); scope(actor, c.status(), current(id));
        UUID comment = UUID.randomUUID();
        db.update("INSERT INTO workflow.comments(id,case_id,author_id,message) VALUES (?,?,?,?)", comment, id, actor.actor().id(), message);
        return db.queryForObject("SELECT created_at FROM workflow.comments WHERE id = ?",
                (rs,n) -> new Comment(comment, message, actor.actor().id(), rs.getObject(1, OffsetDateTime.class)), comment);
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public Page<Comment> comments(Jwt jwt, UUID id, int page, int size) {
        var actor = principal(jwt, Role.ADMIN, Role.MANAGER, Role.AGENT);
        checkPage(page, size);
        var states = db.queryForList("SELECT status FROM workflow.workflow_cases WHERE id = ?", String.class, id);
        if (states.isEmpty()) throw missing();
        scope(actor, Status.valueOf(states.getFirst()), current(id));

        long total = db.queryForObject("SELECT count(*) FROM workflow.comments WHERE case_id = ?", Long.class, id);
        var items = db.query("""
                SELECT id, message, author_id, created_at FROM workflow.comments
                WHERE case_id = ? ORDER BY created_at ASC, id ASC LIMIT ? OFFSET ?
                """, (rs, n) -> new Comment(rs.getObject("id", UUID.class), rs.getString("message"),
                rs.getObject("author_id", UUID.class), rs.getObject("created_at", OffsetDateTime.class)),
                id, size, (long) page * size);
        return page(items, page, size, total);
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public Case byReport(Jwt jwt, UUID reportId) {
        var actor = principal(jwt, Role.ADMIN, Role.MANAGER, Role.AGENT);
        var ids = db.queryForList("SELECT id FROM workflow.workflow_cases WHERE report_id = ?", UUID.class, reportId);
        if (ids.isEmpty()) throw missing();
        var result = view(ids.getFirst());
        scope(actor, result.status(), current(result.id()));
        return result;
    }


    private String scopedWhere(Principal actor, List<Object> args) {
        String where = " FROM workflow.workflow_cases c LEFT JOIN workflow.assignments a ON a.case_id=c.id AND a.ended_at IS NULL WHERE true";
        if (actor.actor().role() == Role.AGENT) {
            where += " AND a.agent_id=? AND a.department_id=?";
            args.add(actor.actor().id()); args.add(actor.department());
        } else if (!actor.admin()) {
            where += " AND (a.department_id=? OR (a.id IS NULL AND c.status NOT IN ('ASSIGNED','IN_PROGRESS','RESOLVED')))";
            args.add(actor.department());
        }
        return where;
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public List<MapScopeEntry> mapScope(Jwt jwt, MapScopeRequest request) {
        var actor = principal(jwt, Role.ADMIN, Role.MANAGER, Role.AGENT);
        if (request == null || request.reportIds() == null || request.reportIds().size() > 1000
                || request.reportIds().stream().anyMatch(Objects::isNull)) throw invalid("Invalid map candidate list");
        UUID department = request.departmentId();
        if (department != null && !actor.admin() && !department.equals(actor.department())) throw denied();
        if (request.reportIds().isEmpty()) return List.of();

        var args = new ArrayList<Object>();
        String where = scopedWhere(actor, args);
        if (department != null) {
            where += " AND a.department_id=?";
            args.add(department);
        }
        String ids = String.join(",", java.util.Collections.nCopies(request.reportIds().size(), "?"));
        args.addAll(request.reportIds());
        return db.query("SELECT c.report_id,c.status,c.category,c.priority" + where + " AND c.report_id IN (" + ids + ")",
                (rs, n) -> new MapScopeEntry(rs.getObject("report_id", UUID.class), Status.valueOf(rs.getString("status")),
                        rs.getString("category"), enumValue(Priority.class, rs.getString("priority"))), args.toArray());
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public Page<CaseRow> cases(Jwt jwt, int page, int size, String sort, UUID reportIdFilter,
                              Status status, String categoryCode, Severity severity, Priority priority) {
        var actor = principal(jwt, Role.ADMIN, Role.MANAGER, Role.AGENT);
        checkPage(page,size);
        var args = new ArrayList<Object>();
        String where = scopedWhere(actor,args);
        if (reportIdFilter != null) { where += " AND c.report_id=?"; args.add(reportIdFilter); }
        if (status != null) { where += " AND c.status=?"; args.add(status.name()); }
        if (categoryCode != null) { where += " AND c.category=?"; args.add(text(categoryCode,64,true)); }
        if (severity != null) { where += " AND c.severity=?"; args.add(severity.name()); }
        if (priority != null) { where += " AND c.priority=?"; args.add(priority.name()); }
        long total = db.queryForObject("SELECT count(*)" + where,Long.class,args.toArray());
        String order = order(sort,Map.of("createdAt","c.created_at","updatedAt","c.updated_at","priority","c.priority"),"c.created_at DESC");
        args.add(size); args.add((long)page*size);
        var ids = db.queryForList("SELECT c.id"+where+" ORDER BY "+order+", c.id ASC LIMIT ? OFFSET ?",UUID.class,args.toArray());
        return page(ids.stream().map(this::row).toList(),page,size,total);
    }

    private CaseRow row(UUID id) {
        return new CaseRow(view(id),current(id),db.queryForObject("SELECT created_at FROM workflow.workflow_cases WHERE id=?",
                OffsetDateTime.class,id));
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public DashboardStats dashboard(Jwt jwt, LocalDate from, LocalDate to, UUID departmentId) {
        var actor = principal(jwt,Role.ADMIN,Role.MANAGER);
        if (java.time.LocalDate.MAX.equals(to) || (from != null && to != null && from.isAfter(to))) throw invalid("Invalid date range");
        if (departmentId != null && !actor.admin() && !departmentId.equals(actor.department())) throw denied();
        var args = new ArrayList<Object>();
        String where = scopedWhere(actor,args);
        if (departmentId != null) { where += " AND a.department_id=?"; args.add(departmentId); }
        if (from != null) { where += " AND c.created_at>=?"; args.add(from.atStartOfDay().atOffset(java.time.ZoneOffset.UTC)); }
        if (to != null) { where += " AND c.created_at<?"; args.add(to.plusDays(1).atStartOfDay().atOffset(java.time.ZoneOffset.UTC)); }
        var counts = grouped("c.status",where,args);
        var categories = grouped("COALESCE(c.category,'UNCLASSIFIED')",where,args);
        var days = grouped("to_char(c.created_at AT TIME ZONE 'UTC','YYYY-MM-DD')",where,args);
        long total = counts.values().stream().mapToLong(Long::longValue).sum();
        return new DashboardStats(Map.of("total",total),counts,categories,days);
    }

    private Map<String,Long> grouped(String field,String where,List<Object> args) {
        var values = new LinkedHashMap<String,Long>();
        db.query("SELECT "+field+",count(*)"+where+" GROUP BY 1 ORDER BY 1",
                (org.springframework.jdbc.core.RowCallbackHandler) rs -> values.put(rs.getString(1),rs.getLong(2)),args.toArray());
        return values;
    }

    @Transactional(readOnly = true)
    public Page<Case> pending(Jwt jwt, int page, int size, String sort, String categoryCode, Severity severity, Priority priority) {
        principal(jwt, Role.ADMIN, Role.MANAGER);
        checkPage(page, size);
        String order = order(sort, Map.of("createdAt","created_at", "priority","priority", "updatedAt","updated_at"), "created_at ASC");
        String where = " FROM workflow.workflow_cases WHERE status = 'AWAITING_VALIDATION'";
        var args = new ArrayList<Object>();
        if (categoryCode != null) { where += " AND category = ?"; args.add(text(categoryCode, 64, true)); }
        if (severity != null) { where += " AND severity = ?"; args.add(severity.name()); }
        if (priority != null) { where += " AND priority = ?"; args.add(priority.name()); }
        long total = db.queryForObject("SELECT count(*)" + where, Long.class, args.toArray());
        args.add(size); args.add((long) page * size);
        var ids = db.queryForList("SELECT id" + where + " ORDER BY " + order + ", id ASC LIMIT ? OFFSET ?", UUID.class, args.toArray());
        return page(ids.stream().map(this::view).toList(), page, size, total);
    }

    @Transactional(readOnly = true)
    public Page<Assignment> myAssignments(Jwt jwt, int page, int size, String sort, Status status) {
        var actor = principal(jwt, Role.AGENT); checkPage(page, size);
        String order = order(sort, Map.of("assignedAt","a.assigned_at", "dueDate","a.due_date", "status","c.status"), "a.assigned_at DESC");
        String where = """
                FROM workflow.assignments a JOIN workflow.workflow_cases c ON c.id = a.case_id
                WHERE a.ended_at IS NULL AND a.agent_id = ? AND a.department_id = ?
                """;
        var args = new ArrayList<Object>(List.of(actor.actor().id(), actor.department()));
        if (status != null) { where += " AND c.status = ?"; args.add(status.name()); }
        long total = db.queryForObject("SELECT count(*) " + where, Long.class, args.toArray());
        args.add(size); args.add((long) page * size);
        return page(db.query("SELECT a.*,c.report_id " + where + " ORDER BY " + order + ", a.id ASC LIMIT ? OFFSET ?",
                (rs,n) -> assignment(rs), args.toArray()), page, size, total);
    }

    @Transactional(readOnly = true)
    public Page<Department> departments(Jwt jwt, int page, int size, String sort) {
        var actor = principal(jwt, Role.ADMIN, Role.MANAGER); checkPage(page, size);
        String order = order(sort, Map.of("name","name"), "name ASC");
        String where = " FROM workflow.departments" + (actor.admin() ? "" : " WHERE active AND id = ?");
        Object[] countArgs = actor.admin() ? new Object[]{} : new Object[]{actor.department()};
        long total = db.queryForObject("SELECT count(*)" + where, Long.class, countArgs);
        Object[] args = actor.admin() ? new Object[]{size,(long)page*size} : new Object[]{actor.department(),size,(long)page*size};
        var items = db.query("SELECT id,name,description,active" + where + " ORDER BY " + order + ",id LIMIT ? OFFSET ?",
                (rs,n) -> new Department(rs.getObject("id",UUID.class),rs.getString("name"),rs.getString("description"),rs.getBoolean("active")), args);
        return page(items,page,size,total);
    }
    @Transactional(readOnly = true)
    public Department myDepartment(Jwt jwt) {
        var actor = principal(jwt, Role.ADMIN, Role.MANAGER, Role.AGENT);
        if (actor.department() == null) {
            return null;
        }
        var rows = db.query("SELECT id,name,description,active FROM workflow.departments WHERE id = ?",
                (rs, n) -> new Department(rs.getObject("id", UUID.class), rs.getString("name"),
                        rs.getString("description"), rs.getBoolean("active")), actor.department());
        return rows.isEmpty() ? null : rows.getFirst();
    }

    @Transactional
    public Department createDepartment(Jwt jwt, DepartmentWrite input) {
        var actor = principal(jwt, Role.ADMIN);
        if (input == null) throw invalid("Department is required");
        String name = text(input.name(),150,true), description = text(input.description(),1000,false);
        boolean active = input.active() == null || input.active();
        UUID id = UUID.randomUUID();
        try { db.update("INSERT INTO workflow.departments(id,name,description,active) VALUES (?,?,?,?)",id,name,description,active); }
        catch (DuplicateKeyException ex) { throw conflict("Department name already exists"); }
        var created = new Department(id,name,description,active);
        auditDepartment(actor.actor().id(), null, created);
        return created;
    }

    @Transactional
    public Department updateDepartment(Jwt jwt, UUID id, DepartmentWrite input) {
        eligibility.lock();
        var actor = principal(jwt, Role.ADMIN);
        if (input == null || input.active() == null) throw invalid("Department and active state are required");
        var updated = new Department(id, text(input.name(), 150, true), text(input.description(), 1000, false), input.active());
        var previous = db.query("SELECT name,description,active FROM workflow.departments WHERE id=? FOR UPDATE",
                (rows, index) -> new Department(id, rows.getString(1), rows.getString(2), rows.getBoolean(3)), id)
                .stream().findFirst().orElseThrow(() -> problem(org.springframework.http.HttpStatus.NOT_FOUND,
                        "DEPARTMENT_NOT_FOUND", "Department not found"));
        if (previous.equals(updated)) return previous;
        if (previous.active() && !updated.active()) eligibility.assertDepartmentCanDeactivate(id);
        try {
            db.update("UPDATE workflow.departments SET name=?,description=?,active=? WHERE id=?",
                    updated.name(), updated.description(), updated.active(), id);
        } catch (DuplicateKeyException ex) {
            throw conflict("Department name already exists");
        }
        auditDepartment(actor.actor().id(), previous, updated);
        return updated;
    }

    @Transactional
    public Page<EligibleAgent> eligibleAgents(Jwt jwt, UUID id, int page, int size) {
        eligibility.lock();
        var actor = principal(jwt, Role.ADMIN, Role.MANAGER);
        checkPage(page, size);
        if (!actor.admin() && !id.equals(actor.department())) throw denied();
        if (!activeDepartment(id)) throw problem(org.springframework.http.HttpStatus.NOT_FOUND,
                "DEPARTMENT_NOT_FOUND", "Active department not found");
        eligibility.assertStaffAvailable(actor.actor().id());
        return directory.eligibleAgents(id, page, size, eligibility.reservedStaff());
    }

    private void auditDepartment(UUID actor, Department previous, Department updated) {
        db.update("""
                INSERT INTO workflow.department_audit(department_id,actor_id,previous_state,new_state)
                VALUES (?,?,CAST(? AS jsonb),CAST(? AS jsonb))
                """, updated.id(), actor, previous == null ? null : json.writeValueAsString(previous),
                json.writeValueAsString(updated));
    }
    @Transactional(readOnly = true)
    public List<PriorityRule> rules(Jwt jwt) {
        principal(jwt, Role.ADMIN);
        return db.query("SELECT category_code,severity,base_priority FROM workflow.priority_rules ORDER BY category_code,severity",
                (rs,n) -> new PriorityRule(rs.getString(1), Severity.valueOf(rs.getString(2)), Priority.valueOf(rs.getString(3))));
    }
    @Transactional
    public List<PriorityRule> replaceRules(Jwt jwt, List<PriorityRule> rules) {
        principal(jwt, Role.ADMIN);
        if (rules == null || rules.size() > 500) throw invalid("At most 500 priority rules");
        Set<String> active = directory.activeCategories(jwt.getTokenValue()), keys = new HashSet<>();
        for (var rule : rules) {
            if (rule == null || rule.categoryCode() == null || rule.severity() == null || rule.basePriority() == null
                    || !active.contains(rule.categoryCode()) || !keys.add(rule.categoryCode() + ":" + rule.severity()))
                throw invalid("Invalid or duplicate priority rule");
        }
        db.execute("LOCK TABLE workflow.priority_rules IN EXCLUSIVE MODE");
        db.update("DELETE FROM workflow.priority_rules");
        for (var rule : rules) db.update("INSERT INTO workflow.priority_rules(category_code,severity,base_priority) VALUES (?,?,?)",
                rule.categoryCode(),rule.severity().name(),rule.basePriority().name());
        return List.copyOf(rules);
    }
    private void recordReview(Locked c,long revision,Decision decision,String category,Severity severity,Priority priority,String reason,Principal actor) {
        db.update("""
                INSERT INTO workflow.review_history(id,case_id,revision,decision,category_code,severity,priority,reason,reviewer_id)
                VALUES (?,?,?,?,?,?,?,?,?)
                """, UUID.randomUUID(),c.id(),revision,decision.name(),category,severity == null ? null : severity.name(),
                priority == null ? null : priority.name(),reason,actor.actor().id());
    }
    private void event(Locked c, long revision, String eventType, String route, Map<String, Object> data) {
        var id = UUID.randomUUID();
        var payload = new LinkedHashMap<>(data); payload.put("workflowRevision", revision);
        var envelope = Map.of("eventId",id.toString(),"eventType",eventType,"schemaVersion",1,"occurredAt",java.time.Instant.now().toString(),
                "producer","workflow-service","correlationId",c.reportId().toString(),"data",payload);
        db.update("INSERT INTO workflow.event_outbox(event_id,case_id,revision,routing_key,body) VALUES (?,?,?,?,?)",
                id,c.id(),revision,route,json.writeValueAsString(envelope));
    }
    private static Assignment assignment(ResultSet rs) throws SQLException {
        return new Assignment(rs.getObject("id",UUID.class),rs.getObject("case_id",UUID.class),rs.getObject("report_id",UUID.class),
                rs.getObject("department_id",UUID.class),rs.getObject("agent_id",UUID.class),rs.getObject("assigned_by",UUID.class),
                rs.getObject("assigned_at",OffsetDateTime.class),rs.getObject("due_date",LocalDate.class));
    }
    private static String text(String value,int max,boolean required) {
        if (value == null || value.isBlank()) { if (required) throw invalid("Required text is missing"); return null; }
        String trimmed = value.strip();
        if (trimmed.codePointCount(0,trimmed.length()) > max) throw invalid("Text exceeds allowed length");
        return trimmed;
    }
    private static String order(String sort, Map<String,String> fields, String defaultOrder) {
        if (sort == null || sort.isBlank()) return defaultOrder;
        String[] parts = sort.split(",",-1);
        if (parts.length != 2 || !fields.containsKey(parts[0]) || !Set.of("asc","desc").contains(parts[1])) throw invalid("Invalid sort");
        return fields.get(parts[0]) + (parts[1].equals("asc") ? " ASC NULLS LAST" : " DESC NULLS LAST");
    }
    private static void checkPage(int page,int size) { if(page < 0 || size < 1 || size > 100) throw invalid("Invalid pagination"); }
    private static <T> Page<T> page(List<T> items,int page,int size,long total) { return new Page<>(items,page,size,total,(total + size - 1)/size); }
}
