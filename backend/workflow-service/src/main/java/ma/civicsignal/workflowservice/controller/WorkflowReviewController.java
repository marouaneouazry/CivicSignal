package ma.civicsignal.workflowservice.controller;

import static ma.civicsignal.workflowservice.dto.WorkflowDtos.*;
import ma.civicsignal.workflowservice.service.WorkflowDuplicateService;
import ma.civicsignal.workflowservice.service.WorkflowExternalAiService;
import ma.civicsignal.workflowservice.service.WorkflowReviewService;
import ma.civicsignal.workflowservice.service.WorkflowStateMachine.Status;
import java.util.List;
import java.util.UUID;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.*;

@RestController
public class WorkflowReviewController {
    private final WorkflowReviewService review;
    private final WorkflowDuplicateService duplicates;
    private final WorkflowExternalAiService externalAi;
    public WorkflowReviewController(WorkflowReviewService review, WorkflowDuplicateService duplicates,
                                    WorkflowExternalAiService externalAi) {
        this.review = review;
        this.duplicates = duplicates;
        this.externalAi = externalAi;
    }

    @GetMapping("/workflow/pending-validation")
    public ResponseEntity<Page<Case>> pending(@AuthenticationPrincipal Jwt jwt,
            @RequestParam(defaultValue="0") int page, @RequestParam(defaultValue="20") int size,
            @RequestParam(required=false) String sort, @RequestParam(required=false) String categoryCode,
            @RequestParam(required=false) Severity severity, @RequestParam(required=false) Priority priority) {
        return noStore(review.pending(jwt,page,size,sort,categoryCode,severity,priority));
    }
    @GetMapping(value="/workflow/cases", params="reportId")
    public ResponseEntity<Case> lookup(@AuthenticationPrincipal Jwt jwt, @RequestParam UUID reportId) {
        return noStore(review.byReport(jwt,reportId));
    }
    @GetMapping(value="/workflow/cases", params="!reportId")
    public ResponseEntity<Page<CaseRow>> cases(@AuthenticationPrincipal Jwt jwt,
            @RequestParam(defaultValue="0") int page, @RequestParam(defaultValue="20") int size,
            @RequestParam(required=false) String sort, @RequestParam(required=false) UUID reportIdFilter,
            @RequestParam(required=false) Status status, @RequestParam(required=false) String categoryCode,
            @RequestParam(required=false) Severity severity, @RequestParam(required=false) Priority priority) {
        return noStore(review.cases(jwt,page,size,sort,reportIdFilter,status,categoryCode,severity,priority));
    }
    @PostMapping("/internal/workflow/report-map-scope")
    public ResponseEntity<List<MapScopeEntry>> mapScope(@AuthenticationPrincipal Jwt jwt, @RequestBody MapScopeRequest request) {
        return noStore(review.mapScope(jwt, request));
    }

    @GetMapping("/stats/dashboard")
    public ResponseEntity<DashboardStats> dashboard(@AuthenticationPrincipal Jwt jwt,
            @RequestParam(required=false) java.time.LocalDate from, @RequestParam(required=false) java.time.LocalDate to,
            @RequestParam(required=false) UUID departmentId) {
        return noStore(review.dashboard(jwt,from,to,departmentId));
    }
    @PostMapping("/workflow/cases/{id}/manual-review")
    public ResponseEntity<Case> manualReview(@AuthenticationPrincipal Jwt jwt, @PathVariable UUID id) {
        return noStore(review.requestManualReview(jwt, id));
    }
    @PutMapping("/workflow/cases/{id}/validate")
    public ResponseEntity<Case> validate(@AuthenticationPrincipal Jwt jwt,@PathVariable UUID id,@RequestBody Validation input) {
        return noStore(review.validate(jwt,id,input));
    }
    @PostMapping("/workflow/cases/{id}/assign")
    public ResponseEntity<Assignment> assign(@AuthenticationPrincipal Jwt jwt,@PathVariable UUID id,@RequestBody AssignmentInput input) {
        return ResponseEntity.status(HttpStatus.CREATED).cacheControl(CacheControl.noStore()).body(review.assign(jwt,id,input));
    }
    @GetMapping("/workflow/my-assignments")
    public ResponseEntity<Page<Assignment>> assignments(@AuthenticationPrincipal Jwt jwt,
            @RequestParam(defaultValue="0") int page,@RequestParam(defaultValue="20") int size,
            @RequestParam(required=false) String sort,@RequestParam(required=false) Status status) {
        return noStore(review.myAssignments(jwt,page,size,sort,status));
    }
    @PutMapping("/workflow/cases/{id}/status")
    public ResponseEntity<Case> status(@AuthenticationPrincipal Jwt jwt,@PathVariable UUID id,@RequestBody StatusChange input) {
        return noStore(review.status(jwt,id,input));
    }
    @GetMapping("/workflow/cases/{id}/comments")
    public ResponseEntity<Page<Comment>> comments(@AuthenticationPrincipal Jwt jwt, @PathVariable UUID id,
            @RequestParam(defaultValue = "0") int page, @RequestParam(defaultValue = "20") int size) {
        return noStore(review.comments(jwt, id, page, size));
    }
    @PostMapping("/workflow/cases/{id}/comments")
    public ResponseEntity<Comment> comment(@AuthenticationPrincipal Jwt jwt,@PathVariable UUID id,@RequestBody CommentInput input) {
        return ResponseEntity.status(HttpStatus.CREATED).cacheControl(CacheControl.noStore()).body(review.comment(jwt,id,input));
    }
    @GetMapping("/workflow/cases/{id}/duplicates")
    public ResponseEntity<CaseDuplicatesResponse> duplicates(@AuthenticationPrincipal Jwt jwt, @PathVariable UUID id) {
        return noStore(duplicates.listForCase(jwt, id));
    }
    @GetMapping("/workflow/cases/{id}/external-ai-approval")
    public ResponseEntity<ExternalAiApprovalView> externalAiApproval(@AuthenticationPrincipal Jwt jwt, @PathVariable UUID id) {
        return noStore(externalAi.getForCase(jwt, id));
    }
    @PostMapping("/workflow/cases/{id}/external-ai-approval")
    public ResponseEntity<ExternalAiApprovalView> approveExternalAi(@AuthenticationPrincipal Jwt jwt, @PathVariable UUID id,
                                                                    @RequestBody ExternalAiApprovalInput input) {
        return noStore(externalAi.approve(jwt, id, input));
    }
    @PostMapping("/workflow/cases/{id}/external-ai-reassessment")
    public ResponseEntity<ExternalAiApprovalView> requestExternalAiReassessment(@AuthenticationPrincipal Jwt jwt,
                                                                                @PathVariable UUID id) {
        return noStore(externalAi.requestReassessment(jwt, id));
    }
    @PostMapping("/workflow/duplicates/{id}/merge")
    public ResponseEntity<DuplicateResult> mergeDuplicate(@AuthenticationPrincipal Jwt jwt, @PathVariable UUID id,
                                                          @RequestBody(required = false) DuplicateDecision input) {
        return noStore(duplicates.merge(jwt, id, input));
    }
    @PostMapping("/workflow/duplicates/{id}/dismiss")
    public ResponseEntity<DuplicateResult> dismissDuplicate(@AuthenticationPrincipal Jwt jwt, @PathVariable UUID id,
                                                            @RequestBody(required = false) DuplicateDecision input) {
        return noStore(duplicates.dismiss(jwt, id, input));
    }
    @GetMapping("/departments")
    public ResponseEntity<Page<Department>> departments(@AuthenticationPrincipal Jwt jwt,
            @RequestParam(defaultValue="0") int page,@RequestParam(defaultValue="20") int size,@RequestParam(required=false) String sort) {
        return noStore(review.departments(jwt,page,size,sort));
    }
    @GetMapping("/departments/my")
    public ResponseEntity<Department> myDepartment(@AuthenticationPrincipal Jwt jwt) {
        var dept = review.myDepartment(jwt);
        return dept == null ? ResponseEntity.noContent().cacheControl(CacheControl.noStore()).build() : noStore(dept);
    }
    @PostMapping("/departments")
    public ResponseEntity<Department> department(@AuthenticationPrincipal Jwt jwt,@RequestBody DepartmentWrite input) {
        return ResponseEntity.status(HttpStatus.CREATED).cacheControl(CacheControl.noStore()).body(review.createDepartment(jwt,input));
    }
    @PutMapping("/departments/{id}")
    public ResponseEntity<Department> updateDepartment(@AuthenticationPrincipal Jwt jwt, @PathVariable UUID id,
                                                       @RequestBody DepartmentWrite input) {
        return noStore(review.updateDepartment(jwt, id, input));
    }
    @GetMapping("/departments/{id}/eligible-agents")
    public ResponseEntity<Page<EligibleAgent>> eligibleAgents(@AuthenticationPrincipal Jwt jwt, @PathVariable UUID id,
            @RequestParam(defaultValue = "0") int page, @RequestParam(defaultValue = "20") int size) {
        return noStore(review.eligibleAgents(jwt, id, page, size));
    }
    @GetMapping("/priority-rules")
    public ResponseEntity<List<PriorityRule>> rules(@AuthenticationPrincipal Jwt jwt) { return noStore(review.rules(jwt)); }
    @PutMapping("/priority-rules")
    public ResponseEntity<List<PriorityRule>> replaceRules(@AuthenticationPrincipal Jwt jwt,@RequestBody List<PriorityRule> rules) {
        return noStore(review.replaceRules(jwt,rules));
    }
    private static <T> ResponseEntity<T> noStore(T body) { return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(body); }
}
