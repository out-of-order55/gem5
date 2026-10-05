"""Compile the production tracker and exercise request identity and reset edges."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]


class LifecycleTest(unittest.TestCase):
    def test_compiled_lifecycle(self):
        source = r'''
#include "src/mem/cache/prefetch/pdip_request_lifecycle.hh"
using T = gem5::prefetch::PdipRequestLifecycle<int>;
void closure(const T &t) {
    auto c=t.snapshot();
    assert(c.issued == c.accepted+c.dropped);
    assert(c.accepted == c.timely+c.late+c.unused+c.inflight+c.resident+
                         c.invalidated+c.noAllocation);
}
int main() {
    T t;
    t.queue(1, 64, 1); t.accept(1);
    // Other prefetcher identity at the same line must do nothing.
    assert(!t.drop(99)); closure(t);
    // A duplicate PDIP request may drop without deleting the first request.
    t.queue(2, 64, 2); t.drop(2); closure(t);
    t.demand(64, true); t.fill(1, true, true); closure(t);
    t.demand(64, false); t.remove(64, true); closure(t);
    assert(t.snapshot().late==1 && t.snapshot().unused==0 && t.snapshot().timely==0);
    t.queue(3, 64, 3); t.accept(3); t.fill(3, false, true);
    t.demand(64, false); t.demand(64, false); t.remove(64, true); closure(t);
    assert(t.snapshot().timely==1);
    t.queue(4, 64, 4); t.accept(4); t.fill(4, false, true);
    t.remove(64, true); closure(t); assert(t.snapshot().unused==1);
    t.queue(5, 64, 5); t.accept(5); t.fill(5, false, true);
    t.remove(64, false); closure(t); assert(t.snapshot().invalidated==1);
    t.queue(6, 64, 6); t.accept(6); t.fill(6, false, false); closure(t);
    assert(t.snapshot().noAllocation==1);
    t.queue(7, 128, 7); t.accept(7);
    t.queue(8, 192, 8); t.accept(8); t.fill(8, false, true);
    t.queue(9, 256, 9);
    t.reset(); closure(t); assert(t.entries.size()==3);
    t.fill(7, true, true); t.demand(192, false); t.remove(128,true);
    t.remove(192,true); t.accept(9); t.fill(9,false,true); t.remove(256,true);
    closure(t); assert(t.snapshot().accepted==0 && t.snapshot().late==0);
    t.queue(10, 64, 10); t.accept(10); closure(t);
    assert(t.snapshot().inflight==1);
    t.fill(10,false,true); closure(t); assert(t.snapshot().resident==1);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            cpp = Path(tmp) / 'lifecycle.cc'
            binary = Path(tmp) / 'lifecycle'
            cpp.write_text(source)
            subprocess.run(['g++', '-std=c++17', '-Wall', '-Werror', '-I', str(ROOT),
                            str(cpp), '-o', str(binary)], check=True, capture_output=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
