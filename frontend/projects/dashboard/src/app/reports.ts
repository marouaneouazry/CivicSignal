import { Component,inject,signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { DashboardApi,CaseRow,Category,Page,statuses,severities,priorities,statusLabel,severityLabel,errorText } from './dashboard-api';
import { ReportTable } from './report-table';
@Component({imports:[FormsModule,ReportTable],templateUrl:'./reports.html'})
export class ReportsPage {
  readonly api=inject(DashboardApi);readonly statuses=statuses;readonly severities=severities;readonly priorities=priorities;
  readonly labels=statusLabel;readonly severityLabels=severityLabel;
  readonly categories=signal<Category[]>([]);readonly categoryError=signal('');
  readonly result=signal<Page<CaseRow>|null>(null);readonly busy=signal(false);readonly error=signal('');
  search='';category='';severity='';status='';priority='';private sequence=0;
  constructor(){const requested=inject(ActivatedRoute).snapshot.queryParamMap.get('status');if(requested&&this.statuses.some(s=>s===requested))this.status=requested;this.api.categories().then(c=>this.categories.set(c)).catch(e=>this.categoryError.set(errorText(e)));void this.load(0);}
  async load(page=0){const sequence=++this.sequence;this.busy.set(true);this.error.set('');this.result.set(null);
    const params:Record<string,string>={page:String(page),size:'20'};
    for(const [key,value] of Object.entries({reportIdFilter:this.search.trim(),categoryCode:this.category,severity:this.severity,status:this.status,priority:this.priority}))if(value)params[key]=value;
    try{const result=await this.api.cases(params);if(sequence===this.sequence)this.result.set(result);}
    catch(e){if(sequence===this.sequence)this.error.set(errorText(e));}finally{if(sequence===this.sequence)this.busy.set(false);}
  }
}
