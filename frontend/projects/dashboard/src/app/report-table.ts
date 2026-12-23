import { categoryName } from 'shared';
import { Component,input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { DatePipe } from '@angular/common';
import { CaseRow,statusLabel,severityLabel } from './dashboard-api';
@Component({selector:'civic-report-table',imports:[RouterLink,DatePipe],template:`
<div class="table-scroll" tabindex="0" aria-label="Tableau des signalements"><table>
<thead><tr><th>Signalement</th><th>Catégorie</th><th>Gravité</th><th>Priorité</th><th>Statut</th><th>Date</th></tr></thead>
<tbody>@for(row of reports();track row.detail.id){<tr>
<th scope="row"><a [routerLink]="['/signalements',row.detail.reportId]">{{row.detail.reportId}}</a></th>
<td data-label="Catégorie">{{categoryName(row.detail.categoryCode)}}</td><td data-label="Gravité">{{severity[row.detail.severity||'']||'—'}}</td><td data-label="Priorité">{{row.detail.priority||'—'}}</td>
<td data-label="Statut"><span class="pill" [attr.data-status]="row.detail.status">{{labels[row.detail.status]||row.detail.status}}</span></td><td data-label="Date">{{row.createdAt|date:'dd/MM/yyyy'}}</td></tr>}
@empty{<tr><td colspan="6">Aucun dossier ne correspond aux filtres.</td></tr>}</tbody></table></div>`})
export class ReportTable {
  readonly categoryName = categoryName;
readonly reports=input.required<readonly CaseRow[]>();readonly labels=statusLabel;readonly severity=severityLabel;}
