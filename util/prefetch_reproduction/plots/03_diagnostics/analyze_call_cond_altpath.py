#!/usr/bin/env python3
"""Read-only first-taken call-conditional miss/FEC validation and analysis."""
from __future__ import annotations
import argparse,csv,json,sqlite3,hashlib,math
from pathlib import Path
from collections import defaultdict,OrderedDict
from analyze_fec_coarse_cause import final_stats,ERROR_PATTERN
from analyze_fec_control_line_window import validate_request_lifetime

def scalar(c,q,args=()):
    return c.execute(q,args).fetchone()[0]
def ratio(n,d):return n/d if d else None
def csv_out(p,rows):
    if not rows:return
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def ro(p):
    c=sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True);c.row_factory=sqlite3.Row;return c

def validate_history_replay(c):
    """Audit snapshot values against commit T/NT updates and warmup state."""
    state={}
    for x in c.execute('SELECT * FROM cc_initial'):
        key=tuple(x[k] for k in ('tid','epoch','callsite','entry'))
        state[key]=tuple(x[k] for k in ('cond_pc','target','ctr','prev_direction','prev_confidence','lookup_valid','last_order','last_tick'))
    events=c.execute('''SELECT event_order AS ord,0 AS query,tid,epoch,callsite,entry,
        cond_pc,target,actual_taken,is_first_taken,lookup_valid,direction,confidence,tick,
        0 AS found,0 AS ctr,0 AS stage,0 AS last_order,0 AS last_tick FROM cc_train
        UNION ALL SELECT c.query_order,1,x.tid,x.epoch,x.callsite,x.entry,
        x.cond_pc,x.target,0,0,x.lookup_valid,x.prev_direction,x.prev_confidence,0,
        x.found,x.ctr,c.stage,x.last_order,x.last_tick
        FROM cc_candidates x JOIN cc_calls c ON c.id=x.call_id WHERE c.in_roi=1
        ORDER BY ord,query''')
    checked=0
    for x in events:
        key=tuple(x[k] for k in ('tid','epoch','callsite','entry'));old=state.get(key)
        if x['query']:
            found=old is not None and x['stage']!=2 and x['entry']!=-1
            if found!=bool(x['found']):raise ValueError('history replay availability mismatch')
            if found:
                actual=tuple(x[k] for k in ('cond_pc','target','ctr','direction','confidence','lookup_valid','last_order','last_tick'))
                if old!=actual:raise ValueError('history replay snapshot mismatch: '+repr((old,actual)))
            checked+=1;continue
        if x['is_first_taken'] and (old is None or old[0]!=x['cond_pc']):
            old=(x['cond_pc'],-1,1,-1,-1,0,0,0)
        if old is not None and old[0]==x['cond_pc']:
            counter=min(3,old[2]+1) if x['actual_taken'] else max(0,old[2]-1)
            state[key]=(old[0],x['target'] if x['actual_taken'] else old[1],counter,
                        x['direction'],x['confidence'],x['lookup_valid'],x['ord'],x['tick'])
    return checked

def validate(run,core=1,micro=False,integrity=True):
    log=(run/'gem5.log').read_text(errors='replace')
    marker='end of controlled call-cond microbenchmark' if micro else 'end of SimPoint interval'
    if marker not in log or ERROR_PATTERN.search(log):raise ValueError('missing completion or simulator error: '+str(run))
    stats=final_stats(run/'stats.txt')
    prefix='board.cache_hierarchy.l1icaches.prefetcher.prefetchers1.' if micro else f'board.cache_hierarchy.l1icaches{core}.prefetcher.prefetchers1.'
    db=run/('pdip-debug.sqlite' if micro else f'pdip-debug.sqlite.core{core}')
    if not db.is_file():raise ValueError('configured monitor database missing')
    config=json.loads((run/'config.json').read_text())
    objects=[]
    def walk(x):
        if isinstance(x,dict):
            if x.get('type')=='PriorityDirectedPrefetcher':objects.append(x)
            for v in x.values():walk(v)
        elif isinstance(x,list):
            for v in x:walk(v)
    walk(config)
    obj=[x for x in objects if x.get('path')+'.'==prefix]
    if len(obj)!=1 or not obj[0].get('call_cond_monitor') or not obj[0].get('monitor_only'):raise ValueError('wrong configured observation instance')
    if integrity:
        for p in run.glob('pdip-debug.sqlite*'):
            if p.name.endswith(('-wal','-shm')):continue
            with ro(p) as c:
                if scalar(c,'PRAGMA integrity_check')!='ok':raise ValueError('DB integrity: '+str(p))
    with ro(db) as c:
        meta=dict(c.execute('SELECT key,value FROM cc_metadata'))
        if meta.get('selection')!='call_frame_first_actual_taken_conditional':raise ValueError('wrong first-taken semantics')
        fec=int(stats[prefix+'finalizedFECs']);cycles=int(stats[prefix+'fecDecodeStallCycles'])
        retired=int(stats[prefix+'retiredMisses']);no_stall=int(stats[prefix+'filteredNoDecodeStall'])
        if retired!=fec+no_stall:raise ValueError('retired/no-stall/FEC stats closure')
        life=validate_request_lifetime(c,fec,cycles,retired,no_stall)
        reqs=int(meta['confirmed_requests']);hits=int(meta['confirmed_hits']);misses=int(meta['confirmed_misses'])
        if reqs!=hits+misses:raise ValueError('new correct-path request closure')
        observed=scalar(c,'SELECT COUNT(*) FROM line_window_requests WHERE confirm_tick>=0 AND access_in_roi=1')
        if misses!=observed:raise ValueError(f'all-miss DB closure: {misses} != {observed}')
        cache_prefix=prefix.split('.prefetcher.')[0]+'.'
        demand_misses=int(stats[cache_prefix+'demandMisses::total'])
        raw_misses=scalar(c,'SELECT COUNT(*) FROM line_window_requests WHERE access_in_roi=1')
        if demand_misses!=raw_misses:raise ValueError(f'cache/ROI demand miss closure: {demand_misses} != {raw_misses}')
        checks={
            'selected_not_taken':"SELECT COUNT(*) FROM cc_branches WHERE taken_ordinal=1 AND actual_taken!=1",
            'NT_has_taken_ordinal':"SELECT COUNT(*) FROM cc_branches WHERE actual_taken=0 AND taken_ordinal IS NOT NULL",
            'duplicate_first':"SELECT COUNT(*) FROM (SELECT frame FROM cc_branches WHERE taken_ordinal=1 GROUP BY frame HAVING COUNT(*)>1)",
            'earlier_taken':"SELECT COUNT(*) FROM cc_branches b WHERE b.taken_ordinal=1 AND EXISTS(SELECT 1 FROM cc_branches a WHERE a.frame=b.frame AND a.cond_ordinal<b.cond_ordinal AND a.actual_taken=1)",
            'future_snapshot':"SELECT COUNT(*) FROM cc_candidates x JOIN cc_calls c ON c.id=x.call_id WHERE x.found=1 AND x.last_order>=c.query_order",
            'invalid_default_direction':"SELECT COUNT(*) FROM cc_branches WHERE lookup_valid=0 AND (direction!=-1 OR confidence!=-1)",
            'bad_target':"SELECT COUNT(*) FROM cc_visits WHERE position=1 AND target_match!=1",
            'duplicate_owned_request':"SELECT COUNT(*) FROM (SELECT request_id FROM cc_visits WHERE new_request=1 AND observed=1 GROUP BY request_id HAVING COUNT(*)>1)",
            'orphan_visit':"SELECT COUNT(*) FROM cc_visits v LEFT JOIN cc_branches b ON b.id=v.branch WHERE b.id IS NULL",
            'miss_without_source':"SELECT COUNT(*) FROM cc_visits v LEFT JOIN line_window_requests r ON r.request_id=v.request_id WHERE v.new_request=1 AND v.observed=1 AND v.miss=1 AND r.request_id IS NULL",
        }
        values={k:scalar(c,q) for k,q in checks.items()}
        if any(values.values()):raise ValueError('first-taken/identity closure: '+repr(values))
        values['history_snapshots_replayed']=validate_history_replay(c)
        return dict(run=str(run),db=str(db),prefix=prefix,retired_misses=retired,no_stall_misses=no_stall,fec_events=fec,stall_cycles=cycles,correct_path_roi_requests=reqs,correct_path_roi_hits=hits,correct_path_roi_misses=misses,all_path_roi_demand_misses=raw_misses,unconfirmed_wrong_path_or_boundary_misses=raw_misses-misses,first_taken_branches=scalar(c,'SELECT COUNT(*) FROM cc_branches WHERE taken_ordinal=1 AND in_roi=1'),**life,**values)

def metrics(db,workload,ordinal,n,key_type=0,cohort='all'):
    with ro(db) as c:
        where='b.taken_ordinal=? AND b.in_roi=1'
        params=[ordinal]
        # Candidate cohorts require online snapshot identity and target match.
        join=''
        if cohort!='all':
            join=' JOIN cc_candidates x ON x.call_id=b.frame AND x.key_type=? '
            params.insert(0,key_type)
            where+=' AND x.found=1 AND x.cond_pc=b.pc AND x.target=b.target'
            base=cohort.removesuffix('_fallthrough')
            if base in ('H','HC'):where+=' AND x.lookup_valid=1 AND x.prev_direction=1 AND x.prev_confidence=2'
            if base in ('C','HC'):where+=' AND x.ctr=3'
            if cohort.endswith('fallthrough'):
                where+=' AND b.pred_taken=0'
        selected=f'SELECT b.id FROM cc_branches b {join} WHERE {where}'
        branches=scalar(c,'SELECT COUNT(*) FROM ('+selected+')',params)
        visits=list(c.execute('SELECT v.*,r.canonical_stall_cycles,r.retire_tick FROM cc_visits v LEFT JOIN line_window_requests r ON r.request_id=v.request_id WHERE v.position<=? AND v.branch IN ('+selected+')',[n]+params))
        hits=misses=reuse=boundary=unknown=0
        mids=set();fec_ids=set();cycles=0;no_fec=unknown_fec=0
        seen=set()
        for v in visits:
            rid=v['request_id']
            if not v['observed']:unknown+=1
            elif not v['new_request']:reuse+=1
            elif not v['access_in_roi']:boundary+=1
            elif v['miss']:
                if rid in seen:raise ValueError('duplicate within selected window')
                seen.add(rid);mids.add(rid);misses+=1
                if v['canonical_stall_cycles'] is None or v['canonical_stall_cycles']<0:unknown_fec+=1
                elif v['canonical_stall_cycles']==0:no_fec+=1
                else:
                    fec_ids.add(rid);cycles+=v['canonical_stall_cycles']
            else:hits+=1
        if len(visits)!=hits+misses+reuse+boundary+unknown:raise ValueError('visit categories do not close')
        if misses!=no_fec+len(fec_ids)+unknown_fec:raise ValueError('miss/FEC closure')
        meta=dict(c.execute('SELECT key,value FROM cc_metadata'))
        all_miss=int(meta['confirmed_misses'])
        all_fec=scalar(c,'SELECT COUNT(*) FROM passive_fec_events')
        all_cycles=scalar(c,'SELECT COALESCE(SUM(stall_cycles),0) FROM passive_fec_events')
        if misses>all_miss or cycles>all_cycles:raise ValueError('target subset exceeds global count')
        return dict(workload=workload,taken_ordinal=ordinal,n=n,key_type=key_type,cohort=cohort,branches=branches,visits=len(visits),requests=hits+misses,hits=hits,misses=misses,buffer_reuse=reuse,boundary=boundary,unknown=unknown,miss_no_fec=no_fec,miss_with_fec=len(fec_ids),miss_fec_unknown=unknown_fec,fec_events=len(fec_ids),stall_cycles=cycles,all_correct_path_roi_misses=all_miss,all_fec_events=all_fec,all_fec_stall_cycles=all_cycles,miss_rate=ratio(misses,hits+misses),miss_share=ratio(misses,all_miss),fec_conversion_rate=ratio(len(fec_ids),no_fec+len(fec_ids)),stall_share=ratio(cycles,all_cycles))

def calls_metrics(db,workload):
    with ro(db) as c:
        rows=[]
        period=int(dict(c.execute('SELECT key,value FROM cc_metadata'))['cpu_period'])
        for kind in (0,1):
            for cohort,gate in [('available','x.found=1'),('H','x.found=1 AND x.lookup_valid=1 AND x.prev_direction=1 AND x.prev_confidence=2'),('C','x.found=1 AND x.ctr=3')]:
                vals=c.execute('SELECT c.*,x.cond_pc,x.target,b.pc AS actual_pc,b.target AS actual_target,b.pred_taken AS actual_pred_taken,v.access_tick AS first_access FROM cc_calls c JOIN cc_candidates x ON x.call_id=c.id LEFT JOIN cc_branches b ON b.id=c.first_branch LEFT JOIN cc_visits v ON v.branch=b.id AND v.position=1 WHERE c.in_roi=1 AND x.key_type=? AND '+gate,(kind,))
                counts=defaultdict(int)
                leads=[]
                for x in vals:
                    counts['candidates']+=1
                    b=x['actual_pc'] is not None
                    if x['outcome']==3:counts['squashed']+=1
                    elif b:
                        if x['actual_pc']==x['cond_pc'] and x['actual_target']==x['target']:
                            counts['matched']+=1
                            if not x['actual_pred_taken']:counts['matched_fallthrough']+=1
                            if x['first_access'] is not None and x['first_access']>=0 and x['ready_tick']>=0:leads.append((x['first_access']-x['ready_tick'])/period)
                        else:counts['first_taken_mismatch']+=1
                    elif x['outcome']==2:counts['no_taken']+=1
                    else:counts['boundary_or_unknown']+=1
                known=sum(counts[k] for k in ('matched','squashed','first_taken_mismatch','no_taken'))
                out=dict(workload=workload,key_type=kind,cohort=cohort)
                out.update({k:counts[k] for k in ('candidates','matched','matched_fallthrough','squashed','first_taken_mismatch','no_taken','boundary_or_unknown')})
                out.update(match_rate=ratio(counts['matched'],known),lead_samples=len(leads),lead_median=sorted(leads)[len(leads)//2] if leads else None)
                rows.append(out)
        return rows

COHORTS=('all','H','C','HC','H_fallthrough','C_fallthrough')
COUNTS=('visits','hits','misses','buffer_reuse','boundary','unknown',
        'miss_no_fec','miss_with_fec','miss_fec_unknown','stall_cycles')

def cohorts(x):
    result=['all']
    if not x['found'] or x['cond_pc']!=x['pc'] or x['candidate_target']!=x['target']:
        return result
    h=x['lookup_valid']==1 and x['prev_direction']==1 and x['prev_confidence']==2
    strong=x['ctr']==3
    if h:result.append('H')
    if strong:result.append('C')
    if h and strong:result.append('HC')
    if not x['pred_taken']:
        if h:result.append('H_fallthrough')
        if strong:result.append('C_fallthrough')
    return result

def all_metrics(db,workload,ordinals,ns):
    """Two streaming passes; avoid rescanning a large DB for each cohort/N."""
    output={}
    with ro(db) as c:
        meta=dict(c.execute('SELECT key,value FROM cc_metadata'))
        total_miss=int(meta['confirmed_misses'])
        total_fec,total_cycles=c.execute('SELECT COUNT(*),COALESCE(SUM(stall_cycles),0) FROM passive_fec_events').fetchone()
        for kind in (0,1):
            for ordinal in ordinals:
                for n in ns:
                    for cohort in COHORTS:
                        r=dict(workload=workload,taken_ordinal=ordinal,n=n,key_type=kind,cohort=cohort,branches=0)
                        r.update({k:0 for k in COUNTS})
                        output[kind,ordinal,n,cohort]=r
        candidate=''' LEFT JOIN cc_candidates x ON x.call_id=b.frame AND x.key_type=? '''
        fields='''b.id,b.pc,b.target,b.pred_taken,b.taken_ordinal,x.found,x.cond_pc,
            x.target AS candidate_target,x.lookup_valid,x.prev_direction,x.prev_confidence,x.ctr'''
        for kind in (0,1):
            for x in c.execute('SELECT '+fields+' FROM cc_branches b'+candidate+' WHERE b.in_roi=1 AND b.taken_ordinal BETWEEN 1 AND 4',(kind,)):
                if x['taken_ordinal'] not in ordinals:continue
                for cohort in cohorts(x):
                    for n in ns:output[kind,x['taken_ordinal'],n,cohort]['branches']+=1
            visits=c.execute('SELECT '+fields+''',v.position,v.observed,v.new_request,
                v.access_in_roi,v.miss,r.canonical_stall_cycles FROM cc_visits v
                JOIN cc_branches b ON b.id=v.branch'''+candidate+'''
                LEFT JOIN line_window_requests r ON r.request_id=v.request_id
                WHERE b.in_roi=1 AND b.taken_ordinal BETWEEN 1 AND 4''',(kind,))
            for x in visits:
                ordinal=x['taken_ordinal']
                if ordinal not in ordinals:continue
                updates={'visits':1}
                if not x['observed']:updates['unknown']=1
                elif not x['new_request']:updates['buffer_reuse']=1
                elif not x['access_in_roi']:updates['boundary']=1
                elif not x['miss']:updates['hits']=1
                else:
                    updates['misses']=1
                    cycles=x['canonical_stall_cycles']
                    if cycles is None or cycles<0:updates['miss_fec_unknown']=1
                    elif cycles==0:updates['miss_no_fec']=1
                    else:updates.update(miss_with_fec=1,stall_cycles=cycles)
                for cohort in cohorts(x):
                    for n in ns:
                        if x['position']>n:continue
                        r=output[kind,ordinal,n,cohort]
                        for key,value in updates.items():r[key]+=value
        for r in output.values():
            r['requests']=r['hits']+r['misses'];r['fec_events']=r['miss_with_fec']
            if r['visits']!=r['requests']+r['buffer_reuse']+r['boundary']+r['unknown']:raise ValueError('visit closure')
            if r['misses']!=r['miss_no_fec']+r['miss_with_fec']+r['miss_fec_unknown']:raise ValueError('miss/FEC closure')
            if r['misses']>total_miss or r['stall_cycles']>total_cycles:raise ValueError('target subset exceeds global count')
            r.update(all_correct_path_roi_misses=total_miss,all_fec_events=total_fec,
                     all_fec_stall_cycles=total_cycles,miss_rate=ratio(r['misses'],r['requests']),
                     miss_share=ratio(r['misses'],total_miss),
                     fec_conversion_rate=ratio(r['miss_with_fec'],r['miss_no_fec']+r['miss_with_fec']),
                     stall_share=ratio(r['stall_cycles'],total_cycles))
    return list(output.values())

def fallthrough_class(x):
    if x['pred_taken']:return 'predicted_taken'
    if x['lookup_valid'] and x['direction']==0:return 'direction_NT'
    if x['lookup_valid'] and x['direction']==1:return 'taken_without_target'
    if not x['early_detected'] and not x['lookup_valid']:return 'branch_not_detected'
    return 'other_or_unknown'

def call_summary(db,workload):
    with ro(db) as c:
        out=dict(workload=workload)
        queries={
            'generated_calls':'in_roi=1',
            'committed_calls':'in_roi=1 AND outcome IN (1,2,4)',
            'squashed_calls':'in_roi=1 AND outcome=3',
            'pending_calls':'in_roi=1 AND outcome=0',
            'calls_with_first_taken':'in_roi=1 AND first_branch>0',
            'complete_no_cond':'in_roi=1 AND outcome=2 AND conds=0',
            'complete_all_cond_NT':'in_roi=1 AND outcome=2 AND conds>0 AND taken=0',
            'no_first_taken_unknown':'in_roi=1 AND first_branch=0 AND outcome IN (1,4)',
            'boundary_calls':'in_roi=0',
        }
        for key,where in queries.items():out[key]=scalar(c,'SELECT COUNT(*) FROM cc_calls WHERE '+where)
        if out['generated_calls']!=out['committed_calls']+out['squashed_calls']+out['pending_calls']:raise ValueError('call outcome closure')
        out['nt_before_first_taken']=scalar(c,'SELECT COALESCE(SUM(cond_ordinal-1),0) FROM cc_branches WHERE in_roi=1 AND taken_ordinal=1')
        for ordinal in (1,2,3,4):out[f'taken_ordinal_{ordinal}']=scalar(c,'SELECT COUNT(*) FROM cc_branches WHERE in_roi=1 AND taken_ordinal=?',(ordinal,))
        out['taken_ordinal_5plus']=scalar(c,'SELECT COUNT(*) FROM cc_branches WHERE in_roi=1 AND taken_ordinal>=5')
        return out

def quantile(values,p):
    if not values:return None
    values=sorted(values);return values[round((len(values)-1)*p)]

def extra_metrics(db,workload):
    """Separate branch path evidence, candidate costs and timing proxies."""
    fall=[];lead=[];candidate=[]
    with ro(db) as c:
        period=int(dict(c.execute('SELECT key,value FROM cc_metadata'))['cpu_period'])
        # Aggregate all dynamic executions of the stored historical PC, including NT.
        for kind in (0,1):
            samples={cohort:defaultdict(list) for cohort in ('available','H','C')}
            counts={cohort:defaultdict(int) for cohort in samples}
            query='''SELECT c.*,x.cond_pc,x.target,x.lookup_valid,x.prev_direction,
                x.prev_confidence,x.ctr,b.pc AS actual_pc,b.target AS actual_target,
                b.pred_taken,b.lookup_valid AS branch_lookup,b.direction,b.early_detected,
                b.fetch_tick,v.access_tick,v.refill_tick,v.observed,v.new_request,v.miss,v.access_in_roi,
                r.canonical_stall_cycles FROM cc_calls c JOIN cc_candidates x ON x.call_id=c.id
                LEFT JOIN cc_branches b ON b.id=c.first_branch
                LEFT JOIN cc_visits v ON v.branch=b.id AND v.position=1
                LEFT JOIN line_window_requests r ON r.request_id=v.request_id
                WHERE c.in_roi=1 AND x.key_type=? AND x.found=1'''
            for x in c.execute(query,(kind,)):
                groups=['available']
                if x['lookup_valid']==1 and x['prev_direction']==1 and x['prev_confidence']==2:groups.append('H')
                if x['ctr']==3:groups.append('C')
                matched=x['actual_pc']==x['cond_pc'] and x['actual_target']==x['target']
                state='boundary_or_unknown'
                if x['outcome']==3:state='squashed'
                elif matched:state='matched'
                elif x['actual_pc'] is not None:state='first_taken_mismatch'
                elif x['outcome']==2:state='complete_no_cond' if not x['conds'] else 'complete_all_cond_NT'
                for group in groups:
                    count=counts[group];count['candidates']+=1;count[state]+=1
                    if not matched:continue
                    branch=dict(pred_taken=x['pred_taken'],lookup_valid=x['branch_lookup'],direction=x['direction'],early_detected=x['early_detected'])
                    path=fallthrough_class(branch);count[path]+=1
                    if x['miss'] and x['new_request'] and x['observed'] and x['access_in_roi']:
                        count[path+'_misses']+=1
                        cycles=x['canonical_stall_cycles']
                        suffix='unknown' if cycles is None or cycles<0 else ('no_fec' if cycles==0 else 'fec')
                        count[path+'_'+suffix]+=1
                        count[path+'_cycles']+=max(0,cycles or 0)
                    if x['observed'] and x['access_tick'] is not None and x['access_tick']>=0 and x['ready_tick']>=0:
                        call_lead=(x['access_tick']-x['ready_tick'])/period
                        cond_ready=x['fetch_tick']+period
                        cond_lead=(x['access_tick']-cond_ready)/period
                        samples[group]['call'].append(call_lead)
                        samples[group]['cond_fetch_proxy'].append(cond_lead)
                        samples[group]['extra_fetch_proxy'].append((cond_ready-x['ready_tick'])/period)
                        if call_lead<0:count['negative_call_lead']+=1
                        if x['miss'] and x['new_request'] and x['refill_tick'] is not None and x['refill_tick']>=x['access_tick']:
                            service=(x['refill_tick']-x['access_tick'])/period
                            samples[group]['miss_service'].append(service)
                            count['service_known_misses']+=1
                            if call_lead>=service:count['demand_service_proxy_covered']+=1
                    else:count['timing_unknown']+=1
                    if x['miss'] and x['new_request'] and x['observed']:
                        count['matched_firstline_new_misses']+=1
                        count['matched_firstline_cycles']+=max(0,x['canonical_stall_cycles'] or 0)
            execution='''SELECT x.lookup_valid,x.prev_direction,x.prev_confidence,x.ctr,
                COUNT(b.id) AS executed,COALESCE(SUM(b.actual_taken),0) AS taken,
                COALESCE(SUM(b.actual_taken=0),0) AS nt,
                COALESCE(SUM(b.actual_taken=1 AND b.taken_ordinal>1 AND b.target=x.target),0) AS later
                FROM cc_calls c JOIN cc_candidates x ON x.call_id=c.id
                LEFT JOIN cc_branches b ON b.frame=c.id AND b.pc=x.cond_pc
                WHERE c.in_roi=1 AND x.key_type=? AND x.found=1 GROUP BY c.id'''
            for x in c.execute(execution,(kind,)):
                groups=['available']
                if x['lookup_valid']==1 and x['prev_direction']==1 and x['prev_confidence']==2:groups.append('H')
                if x['ctr']==3:groups.append('C')
                for group in groups:
                    count=counts[group]
                    count['historical_cond_T_executions']+=x['taken'];count['historical_cond_NT_executions']+=x['nt']
                    if not x['executed']:count['historical_cond_not_executed']+=1
                    elif not x['taken']:count['historical_cond_only_NT']+=1
                    if x['later']:count['later_target_use']+=1
            for group,count in counts.items():
                states=('matched','squashed','first_taken_mismatch','complete_no_cond','complete_all_cond_NT','boundary_or_unknown')
                if count['candidates']!=sum(count[x] for x in states):raise ValueError('candidate outcomes closure')
                base=dict(workload=workload,key_type=kind,cohort=group,history_model='unbounded_commit_history')
                candidate.append(dict(base,**{k:count[k] for k in ('candidates',*states,'historical_cond_T_executions','historical_cond_NT_executions','historical_cond_not_executed','historical_cond_only_NT','later_target_use')},candidate_residency='unknown_not_sampled',candidate_outstanding='unknown_not_sampled'))
                for path in ('predicted_taken','direction_NT','taken_without_target','branch_not_detected','other_or_unknown'):
                    fall.append(dict(base,path=path,matched_branches=count[path],misses=count[path+'_misses'],miss_no_fec=count[path+'_no_fec'],miss_with_fec=count[path+'_fec'],miss_fec_unknown=count[path+'_unknown'],stall_cycles=count[path+'_cycles']))
                for name in ('call','cond_fetch_proxy','extra_fetch_proxy','miss_service'):
                    values=samples[group][name]
                    lead.append(dict(base,timing=name,samples=len(values),p10_cycles=quantile(values,.1),p50_cycles=quantile(values,.5),p90_cycles=quantile(values,.9),negative_samples=sum(x<0 for x in values),service_known_misses=count['service_known_misses'],demand_service_proxy_covered=count['demand_service_proxy_covered'],timing_unknown=count['timing_unknown']))
    return candidate,fall,lead

def aggregate(rows):
    groups=defaultdict(list)
    for r in rows:groups[tuple(r[k] for k in ('taken_ordinal','n','key_type','cohort'))].append(r)
    out=[]
    for group,items in groups.items():
        r=dict(items[0]);r['workload']='Aggregate'
        for key,value in r.items():
            if key not in ('workload','taken_ordinal','n','key_type','cohort') and not key.endswith(('rate','share')):r[key]=sum(x[key] for x in items)
        r.update(miss_rate=ratio(r['misses'],r['requests']),miss_share=ratio(r['misses'],r['all_correct_path_roi_misses']),fec_conversion_rate=ratio(r['miss_with_fec'],r['miss_no_fec']+r['miss_with_fec']),stall_share=ratio(r['stall_cycles'],r['all_fec_stall_cycles']))
        out.append(r)
    return out

def figures(rows,out):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    selected=[r for r in rows if r['taken_ordinal']==1 and r['n']==1 and r['cohort']=='all' and r['key_type']==0]
    names=[r['workload'] for r in selected];xs=range(len(names))
    for metric,label in [('miss_rate','Taken target first-line request miss rate'),('miss_share','Share of correct-path L1-I demand misses'),('stall_share','Share of FEC decode stall cycles')]:
        fig,ax=plt.subplots(figsize=(14,5));ax.bar(xs,[100*r[metric] if r[metric] is not None else math.nan for r in selected]);ax.set_xticks(list(xs),names,rotation=50,ha='right');ax.set_ylabel(label+' (%)');ax.grid(axis='y',alpha=.25);fig.tight_layout()
        for ext in ('png','pdf'):fig.savefig(out/f'{metric}.{ext}',dpi=180)
        plt.close(fig)
    fig,ax=plt.subplots(figsize=(14,5));bottom=[0]*len(selected)
    for key,label in [('miss_no_fec','No FEC'),('miss_with_fec','FEC'),('miss_fec_unknown','Unknown')]:
        y=[r[key] for r in selected];ax.bar(xs,y,bottom=bottom,label=label);bottom=[a+b for a,b in zip(bottom,y)]
    ax.set_xticks(list(xs),names,rotation=50,ha='right');ax.set_ylabel('First-taken target first-line demand misses');ax.legend();fig.tight_layout()
    for ext in ('png','pdf'):fig.savefig(out/f'miss_fec_split.{ext}',dpi=180)
    plt.close(fig)
    lookup={(r['workload'],r['cohort']):r for r in rows if r['taken_ordinal']==1 and r['n']==1 and r['key_type']==0}
    fig,ax=plt.subplots(figsize=(14,5))
    for shift,cohort in ((-.18,'H_fallthrough'),(.18,'C_fallthrough')):
        values=[lookup[name,cohort]['miss_share'] for name in names]
        ax.bar([x+shift for x in xs],[100*x if x is not None else math.nan for x in values],width=.35,label=cohort)
    ax.set_xticks(list(xs),names,rotation=50,ha='right');ax.set_ylabel('First-line misses / all correct-path L1-I misses (%)');ax.legend();fig.tight_layout()
    for ext in ('png','pdf'):fig.savefig(out/f'strong_t_fallthrough_miss_share.{ext}',dpi=180)
    plt.close(fig)

def extra_figures(candidates,leads,out):
    import matplotlib.pyplot as plt
    selected=[r for r in candidates if r['key_type']==0 and r['cohort']=='C']
    names=[r['workload'] for r in selected];xs=list(range(len(names)));bottom=[0]*len(names)
    fig,ax=plt.subplots(figsize=(14,5))
    for key in ('matched','squashed','first_taken_mismatch','complete_no_cond','complete_all_cond_NT','boundary_or_unknown'):
        values=[r[key] for r in selected];ax.bar(xs,values,bottom=bottom,label=key);bottom=[a+b for a,b in zip(bottom,values)]
    ax.set_xticks(xs,names,rotation=50,ha='right');ax.set_ylabel('C candidates at call (unbounded history)');ax.legend(fontsize=8);fig.tight_layout()
    for ext in ('png','pdf'):fig.savefig(out/f'candidate_outcomes.{ext}',dpi=180)
    plt.close(fig)
    selected=[r for r in leads if r['key_type']==0 and r['cohort']=='C' and r['timing']=='call']
    fig,ax=plt.subplots(figsize=(14,5))
    for i,r in enumerate(selected):
        if r['p50_cycles'] is not None:ax.plot([i,i],[r['p10_cycles'],r['p90_cycles']],color='tab:blue');ax.scatter(i,r['p50_cycles'],color='tab:blue')
    ax.set_xticks(list(range(len(selected))),[r['workload'] for r in selected],rotation=50,ha='right');ax.axhline(0,color='grey',linewidth=.8);ax.set_ylabel('Call lead cycles: median, p10-p90 (timing proxy)');fig.tight_layout()
    for ext in ('png','pdf'):fig.savefig(out/f'call_lead_distribution.{ext}',dpi=180)
    plt.close(fig)

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--quick-points',type=Path);p.add_argument('--out',type=Path);p.add_argument('--check-only',action='store_true');p.add_argument('--micro',action='store_true');p.add_argument('--core',type=int,default=1);p.add_argument('--taken-ordinals',type=int,nargs='+',default=[1,2,3,4]);p.add_argument('--n',type=int,nargs='+',default=[1,2,4,8]);p.add_argument('--figures',nargs='*',default=['png','pdf'])
    a=p.parse_args();out=a.out or a.root/'analysis';out.mkdir(parents=True,exist_ok=True)
    if a.micro:runs=[('micro',a.root)]
    elif a.quick_points:
        with a.quick_points.open() as f:points=list(csv.DictReader(f))
        runs=[(x['workload'],a.root/'passive'/x['workload']/'pdip-monitor'/f"simpoint-{x['sid']}") for x in points]
    else:raise ValueError('explicit quick-points scope required')
    if not all(1<=x<=4 for x in a.taken_ordinals) or not all(1<=x<=8 for x in a.n):raise ValueError('supported ordinal 1..4, N 1..8')
    verified=[];rows=[];calls=[];candidates=[];fall=[];leads=[]
    for name,run in runs:
        v=validate(run,a.core,a.micro);v['workload']=name;verified.append(v);print(name,'validated',flush=True)
        if not a.check_only:
            db=Path(v['db']);rows+=all_metrics(db,name,a.taken_ordinals,a.n)
            calls.append(call_summary(db,name));cr,fr,lr=extra_metrics(db,name)
            candidates+=cr;fall+=fr;leads+=lr
    (out/'verification.json').write_text(json.dumps(verified,indent=2)+'\n')
    if not a.check_only:
        rows+=aggregate(rows);csv_out(out/'call-cond-by-workload.csv',calls);csv_out(out/'lead-time-by-workload.csv',leads);csv_out(out/'fallthrough-by-workload.csv',fall);csv_out(out/'altpath-icache-miss-by-workload.csv',rows);csv_out(out/'altpath-fec-by-workload.csv',rows);csv_out(out/'candidate-outcomes-by-workload.csv',candidates)
        (out/'analysis-definition.json').write_text(json.dumps(dict(schema='call-cond-analysis-v2',history='unbounded_commit_history',finite_capacity_replay='deferred; warmup LRU state not recorded',cond_ready='final fetch_tick + 1 CPU cycle; proxy, not earliest BPU detection',timing='call trigger + 1 CPU cycle; demand service proxy; no resource model',candidate_residency='unknown_not_sampled',candidate_outstanding='unknown_not_sampled'),indent=2)+'\n')
        if a.figures:figures(rows,out);extra_figures(candidates,leads,out)
    print(f'completed validation {len(verified)}/{len(runs)}',flush=True)
if __name__=='__main__':main()
