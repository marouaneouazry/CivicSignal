import { Injectable, inject, signal } from '@angular/core';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';

export const gateway = location.hostname === 'localhost' && location.port === '4201' ? 'http://localhost:8080/api' : '/api';
export const statuses = ['SUBMITTED','UNDER_ANALYSIS','AWAITING_VALIDATION','ASSIGNED','IN_PROGRESS','RESOLVED','REJECTED'] as const;
export const severities = ['LOW','MEDIUM','HIGH','CRITICAL'] as const;
export const priorities = ['P1','P2','P3','P4'] as const;
export const statusLabel: Record<string,string> = { SUBMITTED:'Soumis',UNDER_ANALYSIS:'En analyse',AWAITING_VALIDATION:'À valider',ASSIGNED:'Affecté',IN_PROGRESS:'En cours',RESOLVED:'Résolu',REJECTED:'Rejeté' };
export const severityLabel: Record<string,string> = { LOW:'Faible',MEDIUM:'Moyenne',HIGH:'Élevée',CRITICAL:'Critique' };
export interface User {
  id: string;
  email?: string;
  firstName: string;
  lastName: string;
  phone?: string | null;
  departmentId?: string | null;
  createdAt?: string | null;
  enabled: boolean;
  roles: string[];
}
export interface Page<T> { items:T[]; page:number; size:number; totalItems:number; totalPages:number }
export interface Category { code:string; label:string; active:boolean }
export interface Assignment { id:string; caseId:string; reportId:string; departmentId:string; agentId:string; assignedAt:string; dueDate?:string }
export interface CategoryDisagreement {
  hasCitizenSelection: boolean;
  citizenCategoryCode?: string | null;
  predictedCategoryCode: string;
  disagreement: boolean;
  disagreementType: string;
}
export interface SeverityAssessment {
  severity?: string | null;
  status: string;
  provider?: string;
  model?: string | null;
  isTemporaryAssistedProvider?: boolean;
  calibratedProbability?: boolean;
  observableDamage?: string | null;
  justification?: string | null;
  recommendedIntervention?: string | null;
  interventionType?: string | null;
  missingInformation?: string[];
  uncertaintyNotes?: string | null;
  requiresManualReview?: boolean;
}
export interface CostEstimateLine {
  costCategory: string;
  itemCode: string;
  label: string;
  unit: string;
  quantityMin: number;
  quantityMax: number;
  unitPriceMin: string;
  unitPriceMax: string;
  subtotalMin: string;
  subtotalMax: string;
  assumption?: string;
}
export interface CostEstimate {
  available: boolean;
  currency: string;
  minimum?: string | null;
  maximum?: string | null;
  source?: string | null;
  catalogVersion?: string | null;
  catalogType?: string | null;
  isDemonstrationEstimate?: boolean;
  authoritativeMarketPrices?: boolean;
  approvedBudget?: boolean;
  manualValidationStatus?: string;
  interventionLabel?: string;
  itemizedBreakdown?: CostEstimateLine[];
  quantityAssumptions?: string[];
  unitPriceAssumptions?: string[];
  informationRequiringConfirmation?: string[];
}
export interface CaseAnalysis {
  predictedCategory: { code: string; confidence: number };
  predictedSeverity?: { level: string; confidence?: number | null; calibrated?: boolean; provider?: string } | null;
  similarReports: { reportId: string }[];
  modelVersion: string;
  analysisDate: string;
  citizenCategoryCode?: string | null;
  categoryDisagreement?: CategoryDisagreement | null;
  severityAssessment?: SeverityAssessment | null;
  costEstimate?: CostEstimate | null;
  requiresManualReview?: boolean;
  manualReviewReasons?: string[];
  externalProcessingMode?: 'MANUAL_APPROVAL' | 'ACADEMIC_AUTO' | string | null;
}
export interface Case { id:string; reportId:string; categoryCode?:string; severity?:string; priority?:string; status:string; validatedAt?:string; analysis?: CaseAnalysis }
export interface CaseRow { detail:Case; assignment?:Assignment; createdAt:string }
export interface Stats { totals:Record<string,number>; byStatus:Record<string,number>; byCategory:Record<string,number>; byDay:Record<string,number> }
export interface Department { id:string; name:string; active:boolean }
export interface EligibleAgent { id: string; firstName: string; lastName: string }
export interface ReportPhoto { id:string; fileName:string; downloadUrl:string; expiresAt:string }
export interface ReportDetail { description:string; categoryCode?:string; citizenCategoryCode?:string; latitude:number; longitude:number; attachments:ReportPhoto[] }
export interface CaseComment { id:string; message:string; authorId:string; createdAt:string }
export interface DuplicateAuditEntry {
  id: string;
  decision: string;
  canonicalReportId?: string | null;
  mergedReportId?: string | null;
  reviewerId: string;
  reason?: string | null;
  reviewedAt: string;
}
export interface DuplicateLinkView {
  mergedReportId: string;
  canonicalReportId: string;
  duplicateCandidateId: string;
  linkedBy: string;
  linkedAt: string;
  reason?: string | null;
}
export interface DuplicateGeminiEvidence {
  assessment?: string | null;
  status?: string;
  model?: string | null;
  calibratedProbability?: boolean;
  visibleSimilarities?: string[];
  visibleDifferences?: string[];
  environmentalContext?: string[];
  explanation?: string | null;
  uncertaintyNotes?: string | null;
  missingInformation?: string[];
  requiresManualReview?: boolean;
}
export interface DuplicateCandidate {
  id: string;
  sourceReportId: string;
  candidateReportId: string;
  otherReportId: string;
  distanceMeters: number;
  timeDifferenceSeconds: number;
  categoryComparison?: {
    sourceCitizenCategory?: string | null;
    sourcePredictedCategory?: string | null;
    candidateCategory?: string | null;
    candidateCitizenCategory?: string | null;
    categoryMatch?: boolean;
  } | null;
  exactImageMatch: boolean;
  matchedHashCount: number;
  geminiAssessment?: string | null;
  geminiStatus?: string | null;
  geminiEvidence?: DuplicateGeminiEvidence | null;
  modelVersion?: string | null;
  detectedAt: string;
  reviewStatus: 'PENDING_REVIEW' | 'CONFIRMED_DUPLICATE' | 'DISMISSED';
  canonicalReportId?: string | null;
  reviewedBy?: string | null;
  reviewedAt?: string | null;
  reviewReason?: string | null;
  auditHistory: DuplicateAuditEntry[];
}
export interface CaseDuplicatesResponse {
  caseId: string;
  reportId: string;
  canonicalLink?: DuplicateLinkView | null;
  candidates: DuplicateCandidate[];
}
export interface ExternalAiApprovalView {
  caseId: string;
  reportId: string;
  displayState: 'AWAITING_APPROVAL' | 'APPROVED_READY' | 'PENDING_ANALYSIS' | 'IN_PROGRESS' | 'COMPLETED' | 'PARTIAL' | 'UNAVAILABLE' | 'INVALIDATED_CONTENT_CHANGED' | string;
  processingMode?: 'MANUAL_APPROVAL' | 'ACADEMIC_AUTO' | string;
  canApprove: boolean;
  canRequestReassessment: boolean;
  currentPhotoSha256s: string[];
  currentDescriptionSha256?: string | null;
  approvalId?: string | null;
  approvalBasis?: string | null;
  approvedBy?: string | null;
  approvedByRole?: string | null;
  approvedAt?: string | null;
  approvalReason?: string | null;
  approvalStatus?: string | null;
  requestedAt?: string | null;
  completedAt?: string | null;
  lastOutcomeStatus?: string | null;
}
export interface ExternalAiApprovalInput {
  approvalBasis: 'MANUALLY_REVIEWED_NON_SENSITIVE' | 'SYNTHETIC_FIXTURE';
  confirmedAllPhotosReviewed: boolean;
  confirmedDescriptionReviewed: boolean;
  confirmedNoSensitiveData: boolean;
  reviewedPhotoSha256s?: string[];
  reviewedDescriptionSha256?: string | null;
  reason?: string;
  requestAnalysis?: boolean;
}
export interface DuplicateDecisionResult {
  id: string;
  decision: string;
  canonicalReportId?: string | null;
  mergedReportId?: string | null;
  reviewStatus: string;
  reviewedBy?: string | null;
  reviewedAt?: string | null;
  reason?: string | null;
}
interface Session { accessToken:string }
export function errorText(error:unknown):string {
  if (error instanceof HttpErrorResponse) {
    if (error.status === 409 && error.error?.code === 'ANALYSIS_TIMEOUT_NOT_ELAPSED') {
      return 'Le délai d’analyse n’est pas encore écoulé. Réessayez dans un instant.';
    }
    if (error.status === 409 && error.error?.code === 'DUPLICATE_ALREADY_REVIEWED') {
      return 'Ce doublon potentiel a déjà été examiné. Rechargez le dossier.';
    }
    if (error.status === 409 && (error.error?.code === 'DUPLICATE_CYCLE_CONFLICT' || error.error?.code === 'DUPLICATE_CHAIN_CONFLICT' || error.error?.code === 'DUPLICATE_LINK_CONFLICT')) {
      return 'Relation de doublon impossible (conflit ou cycle avec un lien canonique existant).';
    }
    if (error.status === 409) return 'Le dossier a changé ou cette transition est interdite. Rechargez le dossier avant de réessayer.';
    if (error.status === 403) return 'Accès refusé pour votre rôle ou périmètre.';
    if (error.status === 404) return 'Dossier introuvable.';
    if (error.status === 401) return 'Session expirée ou identifiants incorrects.';
    if (error.status === 400) return 'Vérifiez les champs saisis et les règles de validation.';
  }
  return 'Service indisponible. Réessayez.';
}
@Injectable({providedIn:'root'})
export class DashboardApi {
  private http=inject(HttpClient);
  private token:string|null=null;
  private refreshing:Promise<void>|null=null;
  private restoring:Promise<boolean>|null=null;
  private version=0;
  readonly user=signal<User|null>(null);
  manager():boolean { return !!this.user()?.roles.some(r=>r==='ADMIN'||r==='MANAGER'); }
  admin(): boolean {
    const user = this.user();
    return !!user?.enabled && user.roles.includes('ADMIN');
  }
  agent():boolean { return !this.manager() && !!this.user()?.roles.includes('AGENT'); }
  private clear():void { this.version++; this.token=null; this.user.set(null); }
  clearAfterPasswordChange(): void { this.clear(); }
  private async identify():Promise<void> {
    const version=this.version;
    const user=await this.raw<User>('GET','/users/me');
    if (version!==this.version) throw new Error('Session changed');
    if (!user.enabled || !user.roles.some(r=>['ADMIN','MANAGER','AGENT'].includes(r))) { this.clear(); throw new HttpErrorResponse({status:403}); }
    this.user.set(user);
  }
  async login(email:string,password:string):Promise<void> {
    this.clear(); const version=this.version;
    const response=await firstValueFrom(this.http.post<Session>(gateway+'/auth/login',{email,password},{withCredentials:true}));
    if (version!==this.version) throw new Error('Session changed');
    this.token=response.accessToken;
    try { await this.identify(); } catch(e) { await this.logout(); throw e; }
  }
  private refresh():Promise<void> {
    if (!this.refreshing) {
      const version=this.version;
      this.refreshing=firstValueFrom(this.http.post<Session>(gateway+'/auth/refresh',null,{withCredentials:true}))
        .then(s=>{ if(version!==this.version) throw new Error('Session changed'); this.token=s.accessToken; })
        .catch(e=>{ if(version===this.version) this.clear(); throw e; })
        .finally(()=>{this.refreshing=null;});
    }
    return this.refreshing;
  }
  restore():Promise<boolean> {
    if(this.user()) return Promise.resolve(true);
    if(!this.restoring) this.restoring=this.refresh().then(()=>this.identify()).then(()=>true).catch(()=>{this.clear(); return false;}).finally(()=>{this.restoring=null;});
    return this.restoring;
  }
  async logout():Promise<void> {
    this.clear();
    if(this.refreshing) await this.refreshing.catch(()=>undefined);
    await firstValueFrom(this.http.post(gateway+'/auth/logout',null,{withCredentials:true}));
  }
  private raw<T>(method:string,path:string,body?:unknown,params?:Record<string,string>):Promise<T> {
    return firstValueFrom(this.http.request<T>(method,gateway+path,{body,params,headers:this.token?{Authorization:'Bearer '+this.token}:{}}));
  }
  async request<T>(method:string,path:string,body?:unknown,params?:Record<string,string>):Promise<T> {
    const sent=this.token, version=this.version;
    try { return await this.raw<T>(method,path,body,params); }
    catch(e) {
      if(!(e instanceof HttpErrorResponse)||e.status!==401||version!==this.version||!this.user()) throw e;
      if(sent===this.token) await this.refresh();
      try { return await this.raw<T>(method,path,body,params); } catch(retry) { if(retry instanceof HttpErrorResponse && retry.status===401 && version===this.version) this.clear(); throw retry; }
    }
  }
  cases(params:Record<string,string>={}) { return this.request<Page<CaseRow>>('GET','/workflow/cases',undefined,params); }
  comments(caseId: string, page: number) {
    return this.request<Page<CaseComment>>('GET', this.commentPath(caseId), undefined, { page: String(page) });
  }
  addComment(caseId: string, message: string) {
    return this.request<CaseComment>('POST', this.commentPath(caseId), { message });
  }
  caseDuplicates(caseId: string) {
    return this.request<CaseDuplicatesResponse>('GET', '/workflow/cases/' + encodeURIComponent(caseId) + '/duplicates');
  }
  mergeDuplicate(duplicateId: string, body: { reason?: string; canonicalReportId?: string }) {
    return this.request<DuplicateDecisionResult>('POST', '/workflow/duplicates/' + encodeURIComponent(duplicateId) + '/merge', body);
  }
  dismissDuplicate(duplicateId: string, body: { reason?: string }) {
    return this.request<DuplicateDecisionResult>('POST', '/workflow/duplicates/' + encodeURIComponent(duplicateId) + '/dismiss', body);
  }
  externalAiApproval(caseId: string) {
    return this.request<ExternalAiApprovalView>('GET', '/workflow/cases/' + encodeURIComponent(caseId) + '/external-ai-approval');
  }
  approveExternalAi(caseId: string, body: ExternalAiApprovalInput) {
    return this.request<ExternalAiApprovalView>('POST', '/workflow/cases/' + encodeURIComponent(caseId) + '/external-ai-approval', body);
  }
  requestExternalAiReassessment(caseId: string) {
    return this.request<ExternalAiApprovalView>('POST', '/workflow/cases/' + encodeURIComponent(caseId) + '/external-ai-reassessment');
  }
  private commentPath(caseId: string) { return '/workflow/cases/' + encodeURIComponent(caseId) + '/comments'; }
  async notificationStream(cursor: string | undefined, signal: AbortSignal): Promise<Response> {
    const version = this.version;
    const token = this.token;
    if (!token || !this.user()) throw new Error('Session unavailable');
    const connect = (access: string) => fetch(gateway + '/notifications/stream', {
      signal, redirect: 'error', cache: 'no-store',
      headers: { Accept: 'text/event-stream', Authorization: 'Bearer ' + access,
        ...(cursor ? { 'Last-Event-ID': cursor } : {}) },
    });
    const response = await connect(token);
    signal.throwIfAborted();
    if (version !== this.version) throw new Error('Session changed');
    if (response.status !== 401) return response;
    await response.body?.cancel();
    if (token === this.token) await this.refresh();
    signal.throwIfAborted();
    if (!this.token || version !== this.version) throw new Error('Session changed');
    return connect(this.token);
  }
  categories() { return this.request<Category[]>('GET','/categories'); }
  async me(): Promise<User> {
    const user = await this.request<User>('GET', '/users/me');
    this.user.set(user);
    return user;
  }
  async updateProfile(input: { firstName: string; lastName: string; phone: string | null }): Promise<User> {
    const updated = await this.request<User>('PUT', '/users/me', input);
    this.user.set(updated);
    return updated;
  }
  async changePassword(input: { currentPassword: string; newPassword: string }): Promise<void> {
    const sent = this.token, version = this.version;
    const send = () => firstValueFrom(this.http.post<void>(gateway + '/users/me/password', input, {
      withCredentials: true,
      headers: this.token ? { Authorization: 'Bearer ' + this.token } : {},
    }));
    try {
      await send();
    } catch (e) {
      if (!(e instanceof HttpErrorResponse) || e.status !== 401 || version !== this.version || !this.user()) throw e;
      if (sent === this.token) await this.refresh();
      await send();
    }
    this.clear();
  }
  async myDepartment(): Promise<Department | null> {
    try {
      const dept = await this.request<Department | null>('GET', '/departments/my');
      return dept && dept.id ? dept : null;
    } catch {
      return null;
    }
  }
  requestPasswordReset(email: string): Promise<{ message: string }> {
    return firstValueFrom(this.http.post<{ message: string }>(gateway + '/auth/password-reset/request', { email }));
  }
  validateResetToken(token: string): Promise<{ valid: boolean; loginTarget: string }> {
    return firstValueFrom(this.http.post<{ valid: boolean; loginTarget: string }>(gateway + '/auth/password-reset/validate', { token }));
  }
  confirmPasswordReset(token: string, newPassword: string): Promise<{ loginTarget: string }> {
    return firstValueFrom(this.http.post<{ loginTarget: string }>(gateway + '/auth/password-reset/confirm', { token, newPassword }, { withCredentials: true }));
  }
  acceptInvitation(input: { token: string; password: string; firstName: string; lastName: string; phone?: string }) {
    return firstValueFrom(this.http.post<void>(gateway + '/auth/invitations/accept', input));
  }
  eligibleAgents(departmentId: string, page: number, size = 20) {
    return this.request<Page<EligibleAgent>>('GET',
      '/departments/' + encodeURIComponent(departmentId) + '/eligible-agents', undefined,
      { page: String(page), size: String(size) });
  }
  stats() { return this.request<Stats>('GET','/stats/dashboard'); }
  departments(page=0) { return this.request<Page<Department>>('GET','/departments',undefined,{page:String(page),size:'100'}); }
}
