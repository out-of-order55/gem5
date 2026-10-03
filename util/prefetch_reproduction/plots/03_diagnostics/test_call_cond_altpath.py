#!/usr/bin/env python3
"""Independent request-outcome fixtures: no-stall misses, ordinal, and reuse."""
import sqlite3,tempfile,unittest
from pathlib import Path
from analyze_call_cond_altpath import metrics,all_metrics,fallthrough_class,validate_history_replay,ro
class Outcomes(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.p=Path(self.temp.name)/'input.sqlite'
        c=sqlite3.connect(self.p)
        c.executescript('''
CREATE TABLE cc_branches(id,frame,taken_ordinal,in_roi,pc,target,pred_taken);
CREATE TABLE cc_candidates(call_id,key_type,found,cond_pc,target,lookup_valid,prev_direction,prev_confidence,ctr);
CREATE TABLE cc_visits(branch,position,request_id,observed,new_request,access_in_roi,miss);
CREATE TABLE line_window_requests(request_id,canonical_stall_cycles,retire_tick);
CREATE TABLE cc_metadata(key,value);
CREATE TABLE passive_fec_events(stall_cycles);
INSERT INTO cc_branches VALUES(1,10,NULL,1,100,102,0),(2,10,NULL,1,110,112,0),(3,10,1,1,120,200,0);
INSERT INTO cc_candidates VALUES(10,0,1,120,200,1,1,2,3);
INSERT INTO cc_visits VALUES(1,1,999,1,1,1,1),(3,1,101,1,1,1,1),(3,2,102,1,1,1,1),(3,3,101,1,0,1,1);
INSERT INTO line_window_requests VALUES(101,0,1000),(102,7,1000),(999,9,1000);
INSERT INTO cc_metadata VALUES('confirmed_misses','3');
INSERT INTO passive_fec_events VALUES(7),(9);
''');c.commit();c.close()
    def tearDown(self):self.temp.cleanup()
    def test_no_stall_miss_and_fec_are_both_retained(self):
        r=metrics(self.p,'fixture',1,2)
        self.assertEqual((r['misses'],r['miss_no_fec'],r['miss_with_fec'],r['stall_cycles']),(2,1,1,7))
        self.assertEqual(r['branches'],1)
    def test_nt_branches_do_not_take_first_position(self):
        r=metrics(self.p,'fixture',1,1)
        self.assertEqual((r['misses'],r['miss_no_fec'],r['stall_cycles']),(1,1,0))
    def test_shared_source_is_reuse_not_a_new_miss(self):
        r=metrics(self.p,'fixture',1,4)
        self.assertEqual((r['visits'],r['requests'],r['buffer_reuse']),(3,2,1))
        self.assertEqual(r['misses'],2)
    def test_wrong_historical_target_not_covered(self):
        with sqlite3.connect(self.p) as c:c.execute('UPDATE cc_candidates SET target=300')
        r=metrics(self.p,'fixture',1,1,cohort='C_fallthrough')
        self.assertEqual((r['branches'],r['misses']),(0,0))
    def test_high_confidence_and_counter_cohorts_are_separate(self):
        with sqlite3.connect(self.p) as c:c.execute('UPDATE cc_candidates SET ctr=1')
        self.assertEqual(metrics(self.p,'fixture',1,1,cohort='H_fallthrough')['misses'],1)
        self.assertEqual(metrics(self.p,'fixture',1,1,cohort='C_fallthrough')['misses'],0)
    def test_streamed_metrics_preserve_independent_request_oracle(self):
        for r in all_metrics(self.p,'fixture',[1,2],[1,2,4]):
            expected=metrics(self.p,'fixture',r['taken_ordinal'],r['n'],r['key_type'],r['cohort'])
            for key in expected:self.assertEqual(r[key],expected[key],(key,r))
    def test_missing_direction_is_not_not_taken(self):
        self.assertEqual(fallthrough_class(dict(pred_taken=0,lookup_valid=0,direction=-1,early_detected=0)),'branch_not_detected')
        self.assertEqual(fallthrough_class(dict(pred_taken=0,lookup_valid=0,direction=-1,early_detected=1)),'other_or_unknown')
        self.assertEqual(fallthrough_class(dict(pred_taken=0,lookup_valid=1,direction=0,early_detected=1)),'direction_NT')
        self.assertEqual(fallthrough_class(dict(pred_taken=0,lookup_valid=1,direction=1,early_detected=1)),'taken_without_target')
    def test_warmup_history_and_nt_decrement_precede_next_query(self):
        p=Path(self.temp.name)/'history.sqlite'
        with sqlite3.connect(p) as c:
            c.executescript('''
CREATE TABLE cc_initial(tid,epoch,callsite,entry,cond_pc,target,ctr,prev_direction,prev_confidence,lookup_valid,last_order,last_tick);
CREATE TABLE cc_train(event_order,tid,epoch,callsite,entry,cond_pc,target,actual_taken,is_first_taken,lookup_valid,direction,confidence,tick);
CREATE TABLE cc_calls(id,query_order,stage,in_roi);
CREATE TABLE cc_candidates(call_id,tid,epoch,callsite,entry,cond_pc,target,lookup_valid,prev_direction,prev_confidence,found,ctr,last_order,last_tick);
INSERT INTO cc_initial VALUES(0,1,0,500,100,200,3,1,2,1,7,700);
INSERT INTO cc_calls VALUES(1,8,0,1),(2,10,0,1),(3,12,0,1);
INSERT INTO cc_candidates VALUES(1,0,1,0,500,100,200,1,1,2,1,3,7,700),(2,0,1,0,500,100,200,1,0,0,1,2,9,900),(3,0,1,0,500,100,200,1,1,2,1,3,11,1100);
INSERT INTO cc_train VALUES(9,0,1,0,500,100,102,0,0,1,0,0,900),(11,0,1,0,500,100,200,1,1,1,1,2,1100);
''')
        with ro(p) as c:self.assertEqual(validate_history_replay(c),3)
        with sqlite3.connect(p) as c:c.execute('UPDATE cc_candidates SET ctr=3 WHERE call_id=2')
        with ro(p) as c:
            with self.assertRaisesRegex(ValueError,'snapshot mismatch'):validate_history_replay(c)
if __name__=='__main__':unittest.main()
