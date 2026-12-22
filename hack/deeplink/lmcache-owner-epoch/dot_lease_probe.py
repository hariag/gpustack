import json,os,time
from pathlib import Path
from lmcache.integration.vllm.lmcache_mp_connector import LMCacheMPConnector

gate=Path('/out/gate')
OWNER=os.environ.get('DOT_LEASE_OWNER','unknown')
TAGS={'caseA','caseB','tie','miss','deadline','postcancel'}
def epoch():
    return (gate/('owner.'+OWNER+'.epoch')).read_text().strip()
class LeaseProbeConnector(LMCacheMPConnector):
    """Test-only: stop admission after the one native lookup resolves."""
    def _install(self):
        ad=self.scheduler_adapter
        submit, check=ad.maybe_submit_lookup_request,ad.check_lookup_result
        self._probes={}
        def submit_once(rid,*args,**kw):
            sent=submit(rid,*args,**kw)
            st=self._probes.get(rid)
            if sent and st is not None:
                assert 'packed_token_ids' in kw and kw.get('start',0)==0
                assert st.get('kw') is None,'second native lookup'
                st['kw']=kw.copy()
            return sent
        def checked(rid):
            val=check(rid)
            st=self._probes.get(rid)
            if st is None or val is None or st.get('claimed'):
                return val
            assert val in (0,512),(rid,val)
            assert 'kw' in st
            if 'hit' not in st:
                st['hit']=val
                st['epoch']=epoch()
                self._receipt(st['tag'],'pinned',rid,val,st['epoch'])
            if not (gate/(st['tag']+'.'+OWNER+'.admit')).exists():
                return None
            grant=gate/(st['tag']+'.'+OWNER+'.admit')
            if grant.read_text().strip()!=st['epoch'] or epoch()!=st['epoch']:
                self._receipt(st['tag'],'stale',rid,0,st['epoch'])
                return None
            assert val==512,'cold admission prohibited for this experiment'
            st['claimed']=True
            self._receipt(st['tag'],'claimed',rid,val)
            return val
        ad.maybe_submit_lookup_request=submit_once
        ad.check_lookup_result=checked
    def _receipt(self,tag,event,rid,tokens,owner_epoch=None):
        p=gate/(tag+'.'+OWNER+'.'+event)
        q=p.with_suffix(p.suffix+'.tmp')
        q.write_text(json.dumps(dict(tag=tag,event=event,internal_request_id=rid,tokens=tokens,epoch=owner_epoch)))
        q.replace(p)
    def get_num_new_matched_tokens(self,request,num_computed_tokens):
        if not hasattr(self,'_probes'):
            self._install()
        tag=(getattr(request,'kv_transfer_params',None) or {}).get('dot_lease_tag')
        if tag in TAGS:
            assert not num_computed_tokens
            rid=request.request_id
            st=self._probes.setdefault(rid,{'tag':tag})
            assert st['tag']==tag
        return super().get_num_new_matched_tokens(request,num_computed_tokens)
    def _get_or_create_request_tracker(self, request, *args, **kwargs):
        tracker=super()._get_or_create_request_tracker(request,*args,**kwargs)
        state=getattr(self,'_probes',{}).get(request.request_id)
        if state is not None:
            config=dict(tracker.request_configs or {})
            config['dot.owner_epoch']=state.setdefault('submitted_epoch',epoch())
            tracker.request_configs=config
        return tracker
    def update_state_after_alloc(self,request,blocks,num_external_tokens):
        st=getattr(self,'_probes',{}).get(request.request_id)
        if st is not None:
            assert st.get('claimed'),'allocation before owner selection'
            self._receipt(st['tag'],'admitted',request.request_id,num_external_tokens)
            if st['tag']=='deadline' and OWNER=='0':
                until=time.monotonic()+35
                while not (gate/'deadline.0.allow_retrieve').exists():
                    if time.monotonic()>until:
                        raise TimeoutError('bounded lab allocation barrier elapsed')
                    time.sleep(.03)

        return super().update_state_after_alloc(request,blocks,num_external_tokens)
    def request_finished(self,request,block_ids):
        rid=request.request_id
        st=getattr(self,'_probes',{}).pop(rid,None)
        if st is not None and st.get('hit') and not st.get('claimed') and st.get('epoch')==epoch():
            kw=st['kw']
            self.scheduler_adapter.free_lookup_locks(
                packed_token_ids=kw['packed_token_ids'],start=0,end=st['hit'],
                request_id=rid,cache_salt=kw.get('cache_salt',''),
                request_configs=kw.get('request_configs'))
            self._receipt(st['tag'],'released',rid,st['hit'])
        if st is not None and not st.get('claimed'):
            self._receipt(st['tag'],'cancelled',rid,st.get('hit',-1))
        return super().request_finished(request,block_ids)
