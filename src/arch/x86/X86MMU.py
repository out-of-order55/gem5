# -*- mode:python -*-

# Copyright (c) 2020 ARM Limited
# All rights reserved.
#
# The license below extends only to copyright in the software and shall
# not be construed as granting a license to any other intellectual
# property including but not limited to intellectual property relating
# to a hardware implementation of the functionality of the software
# licensed hereunder.  You may use the software subject to the license
# terms below provided that you ensure that this notice is replicated
# unmodified and in its entirety in all distributions of the software,
# modified or unmodified, in source code or in binary form.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are
# met: redistributions of source code must retain the above copyright
# notice, this list of conditions and the following disclaimer;
# redistributions in binary form must reproduce the above copyright
# notice, this list of conditions and the following disclaimer in the
# documentation and/or other materials provided with the distribution;
# neither the name of the copyright holders nor the names of its
# contributors may be used to endorse or promote products derived from
# this software without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
# "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
# LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
# A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
# OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
# SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
# LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
# DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
# THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
# (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
# OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

from m5.objects.BaseMMU import BaseMMU
from m5.objects.X86TLB import X86TLB
from m5.params import NULL, isNullPointer


class X86MMU(BaseMMU):
    type = "X86MMU"
    cxx_class = "gem5::X86ISA::MMU"
    cxx_header = "arch/x86/mmu.hh"
    itb = X86TLB(entry_type="instruction")
    dtb = X86TLB(entry_type="data")

    def addL2TLB(self, size=1536, lookup_latency=8):
        """Enable a per-core, unified, non-inclusive, fully associative STLB.

        L1 walkers still service misses and install translations in both levels.
        No additional walker port or page-table-data cache is introduced.
        """
        if size <= 0 or lookup_latency < 0:
            raise ValueError("L2 TLB size must be positive and latency nonnegative")
        if (not isNullPointer(self.itb.next_level)
                or not isNullPointer(self.dtb.next_level)):
            raise ValueError("X86MMU already has a next-level TLB")
        self.l2 = X86TLB(
            size=size, entry_type="unified", walker=NULL,
            lookup_latency=lookup_latency,
        )
        self.itb.next_level = self.l2
        self.dtb.next_level = self.l2

    @classmethod
    def walkerPorts(cls):
        return ["mmu.itb.walker.port", "mmu.dtb.walker.port"]

    def connectWalkerPorts(self, iport, dport):
        self.itb.walker.port = iport
        self.dtb.walker.port = dport
