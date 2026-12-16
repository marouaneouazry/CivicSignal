import { vi } from 'vitest';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient, HttpErrorResponse } from '@angular/common/http';
import { provideHttpClientTesting, HttpTestingController } from '@angular/common/http/testing';
import { DashboardApi,gateway,errorText } from './dashboard-api';

describe('DashboardApi',()=>{
  let api:DashboardApi, http:HttpTestingController;
  beforeEach(()=>{TestBed.configureTestingModule({providers:[provideHttpClient(),provideHttpClientTesting()]});api=TestBed.inject(DashboardApi);http=TestBed.inject(HttpTestingController);});
  afterEach(()=>http.verify());
  async function login(role='AGENT'){
    const result=api.login('staff@example.test','synthetic');
    const req=http.expectOne(gateway+'/auth/login');expect(req.request.withCredentials).toBe(true);req.flush({accessToken:'synthetic-token'});
    await Promise.resolve();
    const me=http.expectOne(gateway+'/users/me');expect(me.request.headers.get('Authorization')).toBe('Bearer synthetic-token');
    me.flush({id:'agent',enabled:true,roles:[role],firstName:'Test',lastName:'User'});await result;
  }
  it('sends server-side filters and preserves empty page totals',async()=>{
    await login();expect(api.agent()).toBe(true);
    const result=api.cases({status:'ASSIGNED',categoryCode:'POTHOLE',page:'1'});
    const req=http.expectOne(r=>r.url===gateway+'/workflow/cases');
    expect(req.request.params.get('status')).toBe('ASSIGNED');expect(req.request.params.get('categoryCode')).toBe('POTHOLE');
    req.flush({items:[],page:1,size:20,totalItems:0,totalPages:0});expect((await result).totalItems).toBe(0);
  });
  it('returns conflict to staff without retrying mutations',async()=>{
    await login();
    const result=api.request('PUT','/workflow/cases/test/status',{status:'RESOLVED'}).catch(e=>e);
    http.expectOne(gateway+'/workflow/cases/test/status').flush({}, {status:409,statusText:'Conflict'});
    const error=await result;expect(errorText(error)).toContain('transition');expect(error).toBeInstanceOf(HttpErrorResponse);
  });
  it('opens the notification stream with credentials in headers, never the URL',async()=>{
    await login();
    const fetchMock=vi.spyOn(globalThis,'fetch').mockResolvedValue(new Response(null,{status:200}));
    try{
      const cursor='00000000-0000-4000-8000-000000000001';
      await api.notificationStream(cursor,new AbortController().signal);
      expect(fetchMock).toHaveBeenCalledWith(gateway+'/notifications/stream',expect.objectContaining({
        headers:{Accept:'text/event-stream',Authorization:'Bearer synthetic-token','Last-Event-ID':cursor},
      }));
    }finally{fetchMock.mockRestore();}
  });
  it('uses server roles for manager view',async()=>{await login('MANAGER');expect(api.manager()).toBe(true);expect(api.agent()).toBe(false);});
});
