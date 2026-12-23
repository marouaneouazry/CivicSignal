import { categoryName } from 'shared';
import { Component,inject,signal,computed } from '@angular/core';
import { RouterLink } from '@angular/router';
import { DashboardApi,Stats,CaseRow,errorText } from './dashboard-api';
import { ReportTable } from './report-table';
@Component({imports:[RouterLink,ReportTable],templateUrl:'./overview.html'})
export class OverviewPage {
  readonly categoryName = categoryName;

  readonly api=inject(DashboardApi);readonly stats=signal<Stats|null>(null);readonly reports=signal<CaseRow[]|null>(null);
  readonly error=signal('');readonly statsError=signal('');readonly count=signal<number|null>(null);
  readonly breakdown=computed(()=>Object.entries(this.stats()?.byCategory??{}));
  readonly activity=computed(()=>Object.entries(this.stats()?.byDay??{}).slice(-7));
  readonly max=computed(()=>Math.max(1,...this.activity().map(d=>d[1])));
  constructor(){this.load();}
  load(){this.error.set('');this.statsError.set('');this.reports.set(null);this.stats.set(null);this.count.set(null);
    this.api.cases({size:'5'}).then(p=>{this.reports.set(p.items);this.count.set(p.totalItems);}).catch(e=>this.error.set(errorText(e)));
    if(this.api.manager())this.api.stats().then(s=>this.stats.set(s)).catch(e=>this.statsError.set(errorText(e)));
  }
}
