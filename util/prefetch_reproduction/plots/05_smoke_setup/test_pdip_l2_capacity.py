#!/usr/bin/env python3
"""Tests of miss allocation, replacement, address-space identity and reset replay."""
import csv
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'03_diagnostics'))
from pdip_l2_replay import Table, replay


class CapacityTest(unittest.TestCase):
    def test_read_misses_do_not_allocate_or_touch(self):
        t=Table(20,2)
        a,b,c=(1,1,0,0),(2,1,0,0),(3,1,0,0)
        self.assertEqual(t.access(a,0,False,''),(False,None,False))
        self.assertEqual(t.resident,0)
        t.access(a,0,True,'a');t.access(b,0,True,'b')
        t.access(c,0,False,'')
        self.assertTrue(t.access(c,0,True,'c')[2])
        self.assertFalse(t.access(a,0,False,'')[0])
        self.assertTrue(t.access(b,0,False,'')[0])
        self.assertEqual(t.resident,2)

    def test_read_hit_refresh_and_context_identity(self):
        t=Table(20,2)
        a,b,c=(1,1,0,0),(1,2,0,0),(1,1,1,0)
        t.access(a,0,True,'a');t.access(b,0,True,'b')
        t.access(a,0,False,'')
        t.access(c,0,True,'c')
        self.assertTrue(t.access(a,0,False,'')[0])
        self.assertFalse(t.access(b,0,False,'')[0])

    def test_changed_mapping_and_payload_versions(self):
        t=Table(40,2)
        for i in range(3):t.access((i,0,0,0),0,True,str(i))
        self.assertFalse(t.access((0,0,0,0),0,False,'')[0])
        self.assertEqual(t.resident,2)  # other set is empty despite full hot set
        t.access((2,0,0,0),0,True,'new')
        self.assertEqual(t.access((2,0,0,0),0,False,'')[1],'new')

    def test_reset_preserves_state_and_zero_epoch(self):
        header='sequence,event,tick,source,address_space,context,secure,hash,write,hit,payload,bytes,ways'
        events=[('resize',0,0,''),('access',1,0,'aa'*10),('dump',0,0,''),
                ('reset',0,0,''),('access',0,1,'aa'*10),('dump',0,0,''),
                ('reset',0,0,''),('dump',0,0,'')]
        with tempfile.TemporaryDirectory() as d:
            trace=Path(d)/'t.csv'
            with trace.open('w',newline='') as stream:
                w=csv.writer(stream);w.writerow(header.split(','))
                for i,(event,write,hit,payload) in enumerate(events,1):
                    w.writerow([i,event,i,64,1,0,0,0,write,hit,payload,40,2])
            rows,_=replay(trace,[(40,2)],1)
            self.assertEqual(len(rows),3)
            self.assertEqual(rows[1]['read_hits'],1)
            self.assertEqual(rows[1]['reference_content_matches'],1)
            self.assertEqual(rows[2]['reads'],0)
            self.assertEqual(rows[2]['resident_at_end'],1)


if __name__=='__main__':unittest.main()
