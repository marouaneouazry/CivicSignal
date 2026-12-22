package ma.civicsignal.notificationservice.messaging;
import com.rabbitmq.client.GetResponse;
import java.time.OffsetDateTime;
import java.util.Set;
import java.util.UUID;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
record NotificationEvent(UUID id,UUID reportId,String type,UUID agentId,String status,int attempt,byte[] body) {
 static final Set<String> STATUS=Set.of("SUBMITTED","UNDER_ANALYSIS","AWAITING_VALIDATION","ASSIGNED","IN_PROGRESS","RESOLVED","REJECTED");
 static NotificationEvent parse(GetResponse message,JsonMapper json) {
  var p=message.getProps(); require("application/json".equals(p.getContentType())&&Integer.valueOf(2).equals(p.getDeliveryMode()));
  require(message.getBody().length<=1_000_000);
  var root=json.readTree(message.getBody());var id=uuid(root,"eventId");uuid(root,"correlationId");if(root.has("causationId"))uuid(root,"causationId");
  require(id.toString().equalsIgnoreCase(p.getMessageId())&&root.path("schemaVersion").isIntegralNumber()&&root.path("schemaVersion").asInt()==1);
  require(OffsetDateTime.parse(str(root,"occurredAt")).getOffset().getTotalSeconds()==0);
  var type=str(root,"eventType");var producer=str(root,"producer");var d=root.path("data");require(d.isObject());
  UUID report=uuid(d,type.equals("DuplicatesMerged")?"canonicalReportId":"reportId"), agent=null;String status=null,route;
  switch(type) {
   case "ReportStatusChanged" -> {route="workflow.status.changed";require(STATUS.contains(str(d,"oldStatus")));status=str(d,"newStatus");require(STATUS.contains(status));if(d.hasNonNull("changedBy"))uuid(d,"changedBy");}
   case "ReportAssigned" -> {route="workflow.assigned";agent=uuid(d,"agentId");uuid(d,"departmentId");if(d.hasNonNull("dueDate"))java.time.LocalDate.parse(str(d,"dueDate"));}
   case "ReportValidated" -> {route="workflow.validated";uuid(d,"validatedBy");str(d,"category");require(Set.of("LOW","MEDIUM","HIGH","CRITICAL").contains(str(d,"severity")));require(Set.of("P1","P2","P3","P4").contains(str(d,"priority")));}
   case "DuplicatesMerged" -> {route="workflow.duplicates.merged";require(d.path("mergedReportIds").isArray()&&!d.path("mergedReportIds").isEmpty());for(var v:d.path("mergedReportIds"))UUID.fromString(v.asText());}
   case "AIAnalysisCompleted" -> {route="ai.analysis.completed";str(d.path("predictedCategory"),"code");require(d.has("predictedSeverity"));if(!d.get("predictedSeverity").isNull())str(d.get("predictedSeverity"),"level");str(d,"modelVersion");require(d.path("similarReports").isArray());}
   default -> throw new IllegalArgumentException("unsupported event");
  }
  require(producer.equals(type.equals("AIAnalysisCompleted")?"ai-service":"workflow-service"));
  if(!type.equals("AIAnalysisCompleted"))require(d.path("workflowRevision").isIntegralNumber()&&d.path("workflowRevision").asLong()>0);
  Object h=p.getHeaders()==null?null:p.getHeaders().get("civicsignal-attempt");
  require(h==null||h instanceof Integer||h instanceof Long||h instanceof Short||h instanceof Byte);
  long a=h==null?1:((Number)h).longValue();require(a>=1&&a<=3);
  var env=message.getEnvelope();require(a==1?env.getExchange().equals("civicsignal.events")&&env.getRoutingKey().equals(route):env.getExchange().equals("civicsignal.retry.return")&&env.getRoutingKey().equals("notification"));
  return new NotificationEvent(id,report,type,agent,status,(int)a,message.getBody());
 }
 static void require(boolean ok){if(!ok)throw new IllegalArgumentException("Invalid notification event");}
 static String str(JsonNode n,String k){var v=n.path(k);require(v.isTextual()&&!v.asText().isBlank());return v.asText();}
 static UUID uuid(JsonNode n,String k){var v=str(n,k);var id=UUID.fromString(v);require(id.toString().equalsIgnoreCase(v));return id;}
}
