#!/usr/bin/env python3
"""Generate bounded instruction locality, sampled data pressure and MMIO checks."""
import argparse
import json
from pathlib import Path
import subprocess


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    # Fixed-seed stratified samples match both the32 and64-set smoke geometries.
    samples, seed = [], 1
    for i in range(64):
        seed ^= (seed << 13) & 0xffffffff
        seed ^= seed >> 17
        seed ^= (seed << 5) & 0xffffffff
        samples.append(i * 16 + seed % 16)
    lines = ['.text', '.global _start', '_start:',
             'mov $64, %r12', 'mov $0x60000000, %r13', 'jmp block_0']
    for i in range(128):
        lines += ['.balign 128, 0x90', f'block_{i}:',
                  # 16-line rotating stream: shadow16-way hit, real11-way miss.
                  'mov %r12, %rax', 'and $15, %rax', 'shl $16, %rax',
                  'add %r13, %rax',
                  f'mov {samples[i % 64] * 64}(%rax), %rax',
                  '.rept 90', 'nop', '.endr']
        if i < 127:
            lines += [f'jmp block_{i+1}']
        else:
            lines += ['dec %r12', 'jnz block_0']
    # Real uncached loads/stores through PdipMetadataControl: schema, count,
    # current reservation and freeze snapshot. Fail the guest on mismatch.
    lines += ['mov $0x70000000, %r14', 'movq $0, 32(%r14)',
              'mov 40(%r14), %rax', 'test %rax, %rax', 'jz success',
              'cmp $1, %rax', 'jne fail',
              'movq $1, 32(%r14)', 'cmpq $21, 40(%r14)', 'jne fail',
              'cmpq $327680, 16(%r14)', 'jne fail',
              'movq $1, 48(%r14)', 'cmpq $1, 48(%r14)', 'jne fail',
              'movq $7, 32(%r14)', 'mov 40(%r14), %r15',
              'mov 40(%r14), %rax', 'cmp %rax, %r15', 'jne fail',
              'success:', 'xor %edi, %edi', 'jmp done', 'fail:', 'mov $3, %edi',
              'done:', 'mov $60, %eax', 'syscall',
              '.section .note.GNU-stack,"",@progbits']
    source, binary = a.out/'workload.S', a.out/'workload'
    source.write_text('\n'.join(lines)+'\n')
    command = ['/usr/bin/gcc', '-nostdlib', '-static', '-no-pie', str(source), '-o', str(binary)]
    subprocess.run(command, check=True)
    (a.out/'command.json').write_text(json.dumps(command, indent=2)+'\n')


if __name__ == '__main__':
    main()
