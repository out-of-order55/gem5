#!/usr/bin/env python3
"""Generate a bounded dirty-data/geometry/metadata ownership validation binary."""
import argparse
from pathlib import Path
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--out', type=Path, required=True)
a = p.parse_args()
a.out.mkdir(parents=True, exist_ok=False)
lines = ['.text','.global _start','_start:',
    'mov $0x60000000,%r13','mov $0x12345678,%r14','mov $16,%r12',
    'fill_way:','mov $0,%r15','fill_set:','lea (%r13,%r15),%rax',
    'mov %r14,(%rax)','add $512,%r15','cmp $65536,%r15','jne fill_set',
    'add $65536,%r13','dec %r12','jnz fill_way','mfence']


def boundary():
    lines.extend(['xor %edi,%edi','.byte 0x0f,0x04,0x21,0x00'])


def check():
    # The host requests reconfiguration at the phase boundary. Poll the real
    # MMIO busy bit before starting, so eager writeback completion is awaited.
    lines.extend(['mov $0x70000000,%rbx','1: testq $1,24(%rbx)','jnz 1b',
                  'mov $0x60000000,%r13','mov $16,%r12'])
    way, inner = f'check_way_{len(lines)}', f'check_set_{len(lines)}'
    lines.extend([way+':','mov $0,%r15',inner+':','lea (%r13,%r15),%rax',
        'cmp %r14,(%rax)','jne fail','add $512,%r15','cmp $65536,%r15',
        'jne '+inner,'add $65536,%r13','dec %r12','jnz '+way,'mfence'])


boundary()
check(); boundary()
check(); boundary()
lines.extend(['mov $20,%r12','jmp block_0'])
for i in range(256):
    lines.extend(['.balign 128,0x90',f'block_{i}:','.rept 96','nop','.endr'])
    lines.extend([f'jmp block_{i+1}'] if i<255 else ['dec %r12','jnz block_0'])
boundary(); check()
lines.extend(['xor %edi,%edi','mov $60,%eax','syscall','fail:','mov $3,%edi',
              'mov $60,%eax','syscall','.section .note.GNU-stack,"",@progbits'])
source = a.out/'workload.S'
source.write_text('\n'.join(lines)+'\n')
subprocess.run(['/usr/bin/gcc','-nostdlib','-static','-no-pie',str(source),
                '-o',str(a.out/'workload')], check=True)
