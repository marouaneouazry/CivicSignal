package ma.civicsignal.workflowservice.controller;

import java.util.Map;
import ma.civicsignal.workflowservice.service.WorkflowExternalAiService;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/** Internal RS256 machine-authenticated endpoint polled by AIAnalysisWorker for operator-approved reassessments. */
@RestController
public class InternalExternalAiController {
    private final WorkflowExternalAiService externalAi;

    public InternalExternalAiController(WorkflowExternalAiService externalAi) {
        this.externalAi = externalAi;
    }

    @GetMapping("/internal/workflow/external-ai-requests/pending")
    public ResponseEntity<Map<String, Object>> pending(@RequestParam(defaultValue = "5") int limit) {
        return ResponseEntity.ok()
                .cacheControl(CacheControl.noStore())
                .body(externalAi.fetchPendingRequests(limit));
    }
}
