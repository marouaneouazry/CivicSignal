import { inject } from '@angular/core';
import { Routes, Router, CanActivateFn } from '@angular/router';
import { DashboardApi } from './dashboard-api';
const staff:CanActivateFn=()=>{const api=inject(DashboardApi),router=inject(Router);return api.restore().then(ok=>ok||router.createUrlTree(['/connexion']));};
export const admin: CanActivateFn = () => {
  const api = inject(DashboardApi), router = inject(Router);
  return api.restore().then(ok => ok ? api.admin() || router.createUrlTree(['/']) : router.createUrlTree(['/connexion']));
};
export const routes:Routes=[
  {path:'connexion',loadComponent:()=>import('./login').then(p=>p.LoginPage),title:'Connexion · CivicSignal'},
  {path:'mot-de-passe-oublie',loadComponent:()=>import('./forgot-password').then(p=>p.ForgotPasswordPage),title:'Mot de passe oublié · CivicSignal'},
  {path:'reinitialiser-mot-de-passe',loadComponent:()=>import('./reset-password').then(p=>p.ResetPasswordPage),title:'Réinitialiser le mot de passe · CivicSignal'},
  {path:'invitation',loadComponent:()=>import('./invitation-redemption').then(p=>p.InvitationRedemption),title:'Invitation · CivicSignal'},
  {path:'mon-profil',canActivate:[staff],loadComponent:()=>import('./profile').then(p=>p.ProfilePage),title:'Mon profil · CivicSignal'},
  {path:'administration',canActivate:[admin],canActivateChild:[admin],
    loadComponent:()=>import('./administration').then(p=>p.Administration),children:[
      {path:'',pathMatch:'full',redirectTo:'services'},
      {path:'services',data:{kind:'departments'},loadComponent:()=>import('./admin-catalog').then(p=>p.AdminCatalog)},
      {path:'personnel',loadComponent:()=>import('./admin-staff').then(p=>p.AdminStaff)},
      {path:'invitations',loadComponent:()=>import('./admin-invitations').then(p=>p.AdminInvitations)},
      {path:'categories',data:{kind:'categories'},loadComponent:()=>import('./admin-catalog').then(p=>p.AdminCatalog)},
    ]},
  {path:'',canActivate:[staff],loadComponent:()=>import('./overview').then(p=>p.OverviewPage),title:'Vue d’ensemble · CivicSignal'},
  {path:'signalements',canActivate:[staff],loadComponent:()=>import('./reports').then(p=>p.ReportsPage),title:'Signalements · CivicSignal'},
  {path:'carte',canActivate:[staff],loadComponent:()=>import('./reports-map').then(p=>p.ReportsMapPage),title:'Carte des signalements · CivicSignal'},
  {path:'signalements/:id',canActivate:[staff],loadComponent:()=>import('./report-detail').then(p=>p.ReportDetailPage),title:'Dossier · CivicSignal'},
  {path:'notifications',canActivate:[staff],loadComponent:()=>import('./notifications').then(p=>p.NotificationsPage),title:'Notifications · CivicSignal'},
  {path:'**',redirectTo:''}
];
