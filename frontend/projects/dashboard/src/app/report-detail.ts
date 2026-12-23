import { unitName } from './report-detail-text';
import { categoryName } from 'shared';
import { Component,inject,signal,DestroyRef } from '@angular/core';
import { ActivatedRoute,RouterLink } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { DatePipe, DecimalPipe } from '@angular/common';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { DashboardApi,CaseRow,ReportDetail,Category,Department,SeverityAssessment,CostEstimate,ExternalAiApprovalView,severities,priorities,statusLabel,severityLabel,errorText } from './dashboard-api';
import { isTechnicalFallbackText, reportDetailText } from './report-detail-text';
import { ReportComments } from './report-comments';
import { ReportDuplicates } from './report-duplicates';
import { ReportPhotoGallery } from './report-photo-gallery';
import { EligibleAgentPicker } from './eligible-agent-picker';
import { ReportLocationMap } from './report-location-map';
@Component({imports:[RouterLink,FormsModule,DatePipe,DecimalPipe,ReportComments,ReportDuplicates,ReportPhotoGallery,EligibleAgentPicker,ReportLocationMap],templateUrl:'./report-detail.html'})
export class ReportDetailPage {
  private readonly money = new Intl.NumberFormat('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  readonly unitName = unitName;

  jumpTo(section: string) {
    const target = document.getElementById(section);
    if (!target) return;
    target.tabIndex = -1;
    target.focus({preventScroll: true});
    target.scrollIntoView({block: 'start'});
  }

  amount(value?: string | number | null) {
    return value != null && Number.isFinite(Number(value)) ? this.money.format(Number(value)) : '—';
  }

  readonly categoryName = categoryName;

  readonly api=inject(DashboardApi);private route=inject(ActivatedRoute);private destroy=inject(DestroyRef);
  row=signal<CaseRow|null>(null);report=signal<ReportDetail|null>(null);categories=signal<Category[]>([]);departments=signal<Department[]>([]);
  error=signal('');reportError=signal('');optionsError=signal('');feedback=signal('');actionError=signal('');busy=signal(false);loading=signal(true);
  readonly reportLoading = signal(false);
  readonly externalAi = signal<ExternalAiApprovalView | null>(null);
  readonly externalAiBusy = signal(false);
  readonly externalAiError = signal('');
  readonly externalAiFeedback = signal('');
  readonly copy = reportDetailText;
  readonly labels=statusLabel;readonly severityLabels=severityLabel;readonly severities=severities;readonly priorities=priorities;
  id='';private sequence=0;private pollTimer: ReturnType<typeof setTimeout> | null = null;
  category='';severity='';priority='';reason='';department='';agent='';dueDate='';statusNote='';
  readonly approvalBasis = signal<'MANUALLY_REVIEWED_NON_SENSITIVE' | 'SYNTHETIC_FIXTURE'>('MANUALLY_REVIEWED_NON_SENSITIVE');
  readonly confirmedAllPhotos = signal(false);
  readonly confirmedDescription = signal(false);
  readonly confirmedNoSensitive = signal(false);
  readonly approvalReason = signal('');
  constructor(){this.destroy.onDestroy(()=>{this.sequence++;this.clearPoll();});
    this.route.paramMap.pipe(takeUntilDestroyed(this.destroy)).subscribe(p=>{this.id=p.get('id')||'';this.statusNote='';this.resetApprovalForm();void this.load();});
    if(this.api.manager()){this.api.categories().then(c=>this.categories.set(c.filter(category=>category.active))).catch(e=>this.optionsError.set(errorText(e)));void this.loadDepartments();}}
  private clearPoll(): void { if (this.pollTimer !== null) { clearTimeout(this.pollTimer); this.pollTimer = null; } }
  private resetApprovalForm(): void {
    this.confirmedAllPhotos.set(false); this.confirmedDescription.set(false); this.confirmedNoSensitive.set(false);
    this.approvalReason.set(''); this.externalAiError.set(''); this.externalAiFeedback.set('');
  }
  private async loadDepartments(){try{const all:Department[]=[];let p=0;let result;do{result=await this.api.departments(p++);all.push(...result.items.filter(d=>d.active));}while(p<result.totalPages);this.departments.set(all);}catch(e){this.optionsError.set(errorText(e));}}
  async load(){const seq=++this.sequence;this.clearPoll();this.row.set(null);this.report.set(null);this.externalAi.set(null);this.error.set('');this.reportError.set('');this.loading.set(true);
    try{const page=await this.api.cases({reportIdFilter:this.id,size:'1'});if(seq!==this.sequence)return;
      const row=page.items[0];if(!row){this.error.set('Dossier introuvable ou hors de votre périmètre.');return;}
      this.row.set(row);const c=row.detail;
      const aiCode=c.analysis?.predictedCategory.code;
      const preselectAi=aiCode && aiCode!=='OTHER' ? aiCode : '';
      this.category=c.categoryCode||preselectAi||'';
      this.severity=c.severity||c.analysis?.predictedSeverity?.level||'';
      this.priority='';this.reason='';this.department=row.assignment?.departmentId||'';this.agent='';this.dueDate=row.assignment?.dueDate||'';
      void this.loadReport(this.id, seq);
      if (this.api.manager()) void this.loadExternalAiApproval(c.id, seq);
    }catch(e){if(seq===this.sequence)this.error.set(errorText(e));}finally{if(seq===this.sequence)this.loading.set(false);}
  }
  refreshReportPhotos(): void {
    if (this.row() && !this.reportLoading()) void this.loadReport(this.id, this.sequence);
  }
  private async loadReport(reportId: string, seq: number): Promise<void> {
    this.reportLoading.set(true);
    this.reportError.set('');
    try {
      const report = await this.api.request<ReportDetail>('GET', '/reports/' + encodeURIComponent(reportId));
      if (seq === this.sequence) this.report.set(report);
    } catch (error) {
      if (seq === this.sequence) {
        this.report.set(null);
        this.reportError.set(errorText(error));
      }
    } finally {
      if (seq === this.sequence) this.reportLoading.set(false);
    }
  }
  private async action(method:string,suffix:string,body:unknown,success='Action enregistrée.'){const row=this.row();if(!row||this.busy())return;const id=this.id;this.busy.set(true);this.feedback.set('');this.actionError.set('');
    try{await this.api.request(method,'/workflow/cases/'+row.detail.id+'/'+suffix,body);if(id===this.id){this.feedback.set(success);this.statusNote='';await this.load();}}
    catch(e){if(id===this.id)this.actionError.set(errorText(e));}finally{this.busy.set(false);}}
  validate(decision:string){return this.action('PUT','validate',decision==='REJECT'?{decision,reason:this.reason}:{decision,categoryCode:this.category||undefined,severity:this.severity||undefined,priority:this.priority||undefined,reason:this.reason||undefined});}
  requestManualReview() {
    if (!this.api.manager() || this.row()?.detail.status !== 'UNDER_ANALYSIS') return;
    return this.action('POST', 'manual-review', undefined, 'Revue manuelle ouverte. Choisissez la catégorie et la gravité.');
  }
  citizenCategoryCode(): string | null {
    return this.report()?.citizenCategoryCode || this.row()?.detail.analysis?.citizenCategoryCode || null;
  }
  hasCategoryDisagreement(): boolean {
    const analysis = this.row()?.detail.analysis;
    if (!analysis) return false;
    if (analysis.categoryDisagreement) return analysis.categoryDisagreement.disagreement;
    const citizen = this.citizenCategoryCode();
    return !!citizen && citizen !== analysis.predictedCategory.code;
  }
  severityJustification(sa: SeverityAssessment): string | null {
    const status = (sa.status || '').toUpperCase();
    if (status === 'ASSESSED' || (status === 'UNAVAILABLE' && sa.justification && !isTechnicalFallbackText(sa.justification))) {
      return sa.justification || null;
    }
    if (status === 'EXTERNAL_PROCESSING_NOT_APPROVED') return this.copy.analysis.fallbacks.privacyGate;
    if (status === 'APPROVAL_INVALIDATED_CONTENT_CHANGED') return this.copy.analysis.fallbacks.invalidated;
    if (status === 'PROVIDER_DISABLED') return this.copy.analysis.fallbacks.providerDisabled;
    if (status === 'PROVIDER_QUOTA_EXCEEDED') return this.copy.analysis.fallbacks.quotaExceeded;
    if (status === 'PROVIDER_TIMEOUT') return this.copy.analysis.fallbacks.timeout;
    if (sa.justification && !isTechnicalFallbackText(sa.justification)) return sa.justification;
    return this.copy.analysis.fallbacks.unavailable;
  }
  severityUncertainty(sa: SeverityAssessment): string | null {
    const status = (sa.status || '').toUpperCase();
    if (status === 'ASSESSED' || status === 'UNAVAILABLE') {
      if (sa.uncertaintyNotes && !isTechnicalFallbackText(sa.uncertaintyNotes)) return sa.uncertaintyNotes;
      return status === 'UNAVAILABLE' ? this.copy.analysis.fallbacks.uncertainty : null;
    }
    return this.copy.analysis.fallbacks.uncertainty;
  }
  severityMissingInfo(sa: SeverityAssessment): string[] {
    const status = (sa.status || '').toUpperCase();
    if (status !== 'ASSESSED' && status !== 'UNAVAILABLE') return [];
    return (sa.missingInformation || []).filter(item => !!item && !isTechnicalFallbackText(item));
  }
  costConfirmationItems(cost: CostEstimate): string[] {
    return (cost.informationRequiringConfirmation || []).filter(item => !!item && !isTechnicalFallbackText(item));
  }
  isAcademicAutoMode(): boolean {
    const mode = this.externalAi()?.processingMode || this.row()?.detail.analysis?.externalProcessingMode || '';
    return mode.toUpperCase() === 'ACADEMIC_AUTO';
  }
  externalAiState(): string {
    const view = this.externalAi();
    if (view?.displayState) return view.displayState;
    const analysis = this.row()?.detail.analysis;
    const st = (analysis?.severityAssessment?.status || '').toUpperCase();
    if (this.isAcademicAutoMode()) {
      if (!analysis) return 'IN_PROGRESS';
      if (st === 'ASSESSED') return 'COMPLETED';
      return 'PARTIAL';
    }
    if (st === 'ASSESSED') return 'COMPLETED';
    if (st === 'APPROVAL_INVALIDATED_CONTENT_CHANGED') return 'INVALIDATED_CONTENT_CHANGED';
    if (st === 'EXTERNAL_PROCESSING_NOT_APPROVED') return 'AWAITING_APPROVAL';
    if (st) return 'UNAVAILABLE';
    return 'AWAITING_APPROVAL';
  }
  externalAiStateLabel(): string {
    const st = this.externalAiState();
    if (this.isAcademicAutoMode()) {
      return this.copy.analysis.externalAi.autoStatusLabels[st] || this.copy.analysis.externalAi.statusLabels[st] || st;
    }
    return this.copy.analysis.externalAi.statusLabels[st] || st;
  }
  canSubmitExternalApproval(): boolean {
    return !this.externalAiBusy() && !!this.externalAi()?.canApprove
      && this.confirmedAllPhotos() && this.confirmedDescription() && this.confirmedNoSensitive();
  }
  async loadExternalAiApproval(caseId: string, seq: number): Promise<void> {
    try {
      const view = typeof this.api.externalAiApproval === 'function'
        ? await this.api.externalAiApproval(caseId)
        : await this.api.request<ExternalAiApprovalView>('GET', '/workflow/cases/' + encodeURIComponent(caseId) + '/external-ai-approval');
      if (seq !== this.sequence || !view || !view.displayState) return;
      this.externalAi.set(view);
      if (view.displayState === 'PENDING_ANALYSIS' || view.displayState === 'IN_PROGRESS') {
        this.schedulePoll(caseId, seq);
      }
    } catch {
      // Optional endpoint in legacy mocks; leave externalAi null safely
    }
  }
  private schedulePoll(caseId: string, seq: number): void {
    this.clearPoll();
    this.pollTimer = setTimeout(async () => {
      if (seq !== this.sequence) return;
      try {
        const view = typeof this.api.externalAiApproval === 'function'
          ? await this.api.externalAiApproval(caseId)
          : await this.api.request<ExternalAiApprovalView>('GET', '/workflow/cases/' + encodeURIComponent(caseId) + '/external-ai-approval');
        if (seq !== this.sequence || !view) return;
        this.externalAi.set(view);
        if (view.displayState === 'PENDING_ANALYSIS' || view.displayState === 'IN_PROGRESS') {
          this.schedulePoll(caseId, seq);
        } else {
          await this.load();
        }
      } catch {
        // stop polling quietly on transient error; manual refresh button remains available
      }
    }, 3000);
  }
  async approveExternalAi(): Promise<void> {
    const row = this.row();
    const view = this.externalAi();
    if (!row || !view || !this.canSubmitExternalApproval()) return;
    const seq = this.sequence;
    this.externalAiBusy.set(true);
    this.externalAiError.set('');
    this.externalAiFeedback.set('');
    try {
      const payload = {
        approvalBasis: this.approvalBasis(),
        confirmedAllPhotosReviewed: this.confirmedAllPhotos(),
        confirmedDescriptionReviewed: this.confirmedDescription(),
        confirmedNoSensitiveData: this.confirmedNoSensitive(),
        reviewedPhotoSha256s: view.currentPhotoSha256s,
        reviewedDescriptionSha256: view.currentDescriptionSha256 || undefined,
        reason: this.approvalReason().trim() || undefined,
        requestAnalysis: true,
      };
      const updated = typeof this.api.approveExternalAi === 'function'
        ? await this.api.approveExternalAi(row.detail.id, payload)
        : await this.api.request<ExternalAiApprovalView>('POST', '/workflow/cases/' + encodeURIComponent(row.detail.id) + '/external-ai-approval', payload);
      if (seq !== this.sequence) return;
      this.externalAi.set(updated);
      this.externalAiFeedback.set(this.copy.analysis.externalAi.approvedFeedback);
      if (updated?.displayState === 'PENDING_ANALYSIS') {
        this.schedulePoll(row.detail.id, seq);
      }
    } catch (e) {
      if (seq === this.sequence) this.externalAiError.set(errorText(e));
    } finally {
      if (seq === this.sequence) this.externalAiBusy.set(false);
    }
  }
  async retryExternalAiReassessment(): Promise<void> {
    const row = this.row();
    if (!row || this.externalAiBusy()) return;
    const seq = this.sequence;
    this.externalAiBusy.set(true);
    this.externalAiError.set('');
    this.externalAiFeedback.set('');
    try {
      const updated = typeof this.api.requestExternalAiReassessment === 'function'
        ? await this.api.requestExternalAiReassessment(row.detail.id)
        : await this.api.request<ExternalAiApprovalView>('POST', '/workflow/cases/' + encodeURIComponent(row.detail.id) + '/external-ai-reassessment');
      if (seq !== this.sequence) return;
      this.externalAi.set(updated);
      this.externalAiFeedback.set(this.copy.analysis.externalAi.reassessmentFeedback);
      if (updated?.displayState === 'PENDING_ANALYSIS') {
        this.schedulePoll(row.detail.id, seq);
      }
    } catch (e) {
      if (seq === this.sequence) this.externalAiError.set(errorText(e));
    } finally {
      if (seq === this.sequence) this.externalAiBusy.set(false);
    }
  }
  selectDepartment(department: string) { this.department=department; this.agent=''; }
  assign(){
    if (!this.department || !this.agent) return;
    return this.action('POST','assign',{departmentId:this.department,agentId:this.agent,dueDate:this.dueDate||undefined});
  }
  status(status:string){return this.action('PUT','status',{status,comment:this.statusNote.trim()||undefined});}
}
