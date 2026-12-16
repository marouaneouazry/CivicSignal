import { inject } from '@angular/core';
import { Routes, Router, CanActivateFn } from '@angular/router';
import { DashboardApi } from './dashboard-api';
const staff:CanActivateFn=()=>{const api=inject(DashboardApi),router=inject(Router);return api.restore().then(ok=>ok||router.createUrlTree(['/connexion']));};
export const routes:Routes=[
  {path:'connexion',loadComponent:()=>import('./login').then(p=>p.LoginPage),title:'Connexion · CivicSignal'},
  {path:'',canActivate:[staff],loadComponent:()=>import('./overview').then(p=>p.OverviewPage),title:'Vue d’ensemble · CivicSignal'},
  {path:'signalements',canActivate:[staff],loadComponent:()=>import('./reports').then(p=>p.ReportsPage),title:'Signalements · CivicSignal'},
  {path:'signalements/:id',canActivate:[staff],loadComponent:()=>import('./report-detail').then(p=>p.ReportDetailPage),title:'Dossier · CivicSignal'},
  {path:'notifications',canActivate:[staff],loadComponent:()=>import('./notifications').then(p=>p.NotificationsPage),title:'Notifications · CivicSignal'},
  {path:'**',redirectTo:''}
];
