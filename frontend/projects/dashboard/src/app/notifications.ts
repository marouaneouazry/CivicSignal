import { Component, DestroyRef, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { DashboardApi, Page, errorText } from './dashboard-api';

interface Notice { id:string; title:string; message:string; read:boolean; createdAt:string }
interface Preferences { inAppEnabled:boolean; emailEnabled:boolean }

@Component({
  imports:[DatePipe],
  template: `
  <section class="stack">
    <div class="row"><h1>Notifications</h1><button (click)="load()">Actualiser</button></div>
    @if(error()){<p role="alert">{{error()}}</p>}
    @if(!live()){<p role="status">Connexion temps réel en attente.</p>}
    @if(result();as page){
      @for(n of page.items;track n.id){
        <article class="card stack inbox-row"><div class="row"><h2>{{n.title}}</h2><time [attr.datetime]="n.createdAt">{{n.createdAt|date:'dd/MM/yyyy HH:mm'}}</time></div>
        <p>{{n.message}}</p>@if(!n.read){<button [disabled]="mutating()" (click)="mark(n)">Marquer comme lue</button>}</article>
      }@empty{<p>Aucune notification.</p>}
      @if(page.totalPages>1){<div class="row"><button [disabled]="page.page===0" (click)="load(page.page-1)">Précédent</button>
      <span>Page {{page.page+1}} / {{page.totalPages}}</span><button [disabled]="page.page+1>=page.totalPages" (click)="load(page.page+1)">Suivant</button></div>}
    }@else if(!error()){<p role="status">Chargement…</p>}
    @if(preferences();as p){<article class="card stack"><h2>Préférences</h2>
      <label><input type="checkbox" [checked]="p.inAppEnabled" [disabled]="mutating()" (change)="save({inAppEnabled:$any($event.target).checked,emailEnabled:p.emailEnabled})"> Dans l’application</label>
      <label><input type="checkbox" [checked]="p.emailEnabled" [disabled]="mutating()" (change)="save({inAppEnabled:p.inAppEnabled,emailEnabled:$any($event.target).checked})"> Par e-mail</label>
    </article>}
  </section>`,
})
export class NotificationsPage {
  private readonly api=inject(DashboardApi);
  private readonly abort=new AbortController();
  private readonly owner=this.api.user()?.id;
  private generation=0;
  private refreshTimer?:ReturnType<typeof setTimeout>;
  private cursor?:string;
  readonly result=signal<Page<Notice>|null>(null);
  readonly preferences=signal<Preferences|null>(null);
  readonly error=signal('');
  readonly live=signal(false);
  readonly mutating=signal(false);

  constructor(){
    inject(DestroyRef).onDestroy(()=>{this.abort.abort();clearTimeout(this.refreshTimer);});
    void this.load();
    void this.api.request<Preferences>('GET','/notifications/preferences').then(p=>{
      if(this.active())this.preferences.set(p);
    }).catch(e=>{if(this.active())this.error.set(errorText(e));});
    void this.watch();
  }

  private active(){return !this.abort.signal.aborted && !!this.owner && this.api.user()?.id===this.owner;}

  async load(page=this.result()?.page??0){
    if(!this.active())return;
    const generation=++this.generation;
    this.error.set('');
    try{
      const result=await this.api.request<Page<Notice>>('GET','/notifications',undefined,{page:String(page)});
      if(this.active()&&generation===this.generation)this.result.set(result);
    }catch(e){if(this.active()&&generation===this.generation)this.error.set(errorText(e));}
  }

  async mark(n:Notice){
    await this.mutate(async()=>{
      await this.api.request<void>('PUT','/notifications/'+encodeURIComponent(n.id)+'/read');
      await this.load();
    });
  }

  async save(p:Preferences){
    await this.mutate(async()=>{
      const saved=await this.api.request<Preferences>('PUT','/notifications/preferences',p);
      if(this.active())this.preferences.set(saved);
    });
  }

  private async mutate(action:()=>Promise<void>){
    if(!this.active()||this.mutating())return;
    this.mutating.set(true);
    this.error.set('');
    try{await action();}
    catch(e){if(this.active())this.error.set(errorText(e));}
    finally{this.mutating.set(false);}
  }

  private async watch(){
    let delay=1000;
    while(this.active()){
      try{
        const response=await this.api.notificationStream(this.cursor,this.abort.signal);
        if(response.status===409){
          this.cursor=undefined;
          await response.body?.cancel();
          await this.load();
        }else if(response.ok&&response.body&&response.headers.get('content-type')?.startsWith('text/event-stream')){
          this.live.set(true);
          await this.consume(response.body);
          delay=1000;
        }else{
          await response.body?.cancel();
          if(response.status===401||response.status===403)return;
        }
      }catch{ /* A disconnected stream does not invalidate the list already loaded. */ }
      finally{this.live.set(false);}
      if(!this.active())return;
      await new Promise<void>(resolve=>setTimeout(resolve,delay));
      delay=Math.min(delay*2,30000);
    }
  }

  private async consume(body:ReadableStream<Uint8Array>){
    const reader=body.getReader();
    const decoder=new TextDecoder();
    let buffer='', event='', id='';
    try{
      while(this.active()){
        const frame=await reader.read();
        if(frame.done)return;
        buffer+=decoder.decode(frame.value,{stream:true});
        let end:number;
        while((end=buffer.indexOf('\n'))>=0){
          const line=buffer.slice(0,end).replace(/\r$/,'');
          buffer=buffer.slice(end+1);
          if(line.startsWith('id:'))id=line.slice(3).trim();
          else if(line.startsWith('event:'))event=line.slice(6).trim();
          else if(!line){
            if(event==='notification.created'&&/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)&&id!==this.cursor){
              this.cursor=id;
              clearTimeout(this.refreshTimer);
              this.refreshTimer=setTimeout(()=>{void this.load();},250);
            }
            event='';id='';
          }
        }
        if(buffer.length>65536)throw new Error('Invalid stream frame');
      }
    }finally{await reader.cancel().catch(()=>undefined);reader.releaseLock();}
  }
}
