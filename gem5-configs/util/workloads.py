# Copyright (c) 2024-2025 Technical University of Munich
# All rights reserved.
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.


from .arguments import args


svr_workloads = {}

JAVA_ARCH = "amd64" if args.isa == "X86" else "arm64"
JAVA11 = f"/usr/lib/jvm/java-11-openjdk-{JAVA_ARCH}/bin/java"
JAVA21 = f"/usr/lib/jvm/java-21-openjdk-{JAVA_ARCH}/bin/java"

# BenchBase previously resumed a live OpenJDK 21 C2 compiler after the
# KVM-to-gem5 checkpoint and consistently crashed in compute_tree_cost().
# Limit compilation to C1 while retaining the scalar x86-64 compatibility
# settings needed when the checkpoint is created under KVM.
BENCHBASE_C2_OPTIONS = (
    "-XX:+UnlockDiagnosticVMOptions "
    "-XX:UseAVX=0 -XX:UseSSE=2 -XX:-UseFMA "
    "-XX:-UseBMI1Instructions -XX:-UseBMI2Instructions "
    "-XX:-UseAES -XX:-UseAESIntrinsics -XX:-UseCLMUL "
    "-XX:-UseCRC32Intrinsics -XX:-UseSSE42Intrinsics "
    "-XX:-UsePopCountInstruction -XX:-UseSuperWord"
)

BENCHBASE_JVM_OPTIONS = "-XX:TieredStopAtLevel=1 " + BENCHBASE_C2_OPTIONS


def benchbase_jvm_options():
    if args.benchbase_jit_mode == "legacy-c2":
        return ""
    if args.benchbase_jit_mode == "c2":
        return BENCHBASE_C2_OPTIONS
    return BENCHBASE_JVM_OPTIONS

### Own Benchmarks ###################################################################


def writeRunScript(cfg, cpu=1):
    urlfile = cfg["urlfile"]
    dcfile = cfg["dcfile"]
    container = cfg["container"]
    test_ip = "0.0.0.0"
    # Two client workers keep the Atomic guest's network and service cores
    # making progress while each request still requires HTTP 200.
    conc = cfg.get("direct_concurrency", 1 if cfg.get("direct_services", False) else 2)
    warmup_conc = cfg.get("direct_warmup_concurrency", conc)
    # home = "root"
    home = "home/gem5"
    n_invocations=cfg["invocations"]
    direct_measurements=cfg.get("direct_measurements", n_invocations)
    direct_delay=cfg.get("direct_delay_us", 0)
    n_warming=cfg["warming"]
    direct_services = cfg.get("direct_services", False)
    if direct_services:
        pinned_service = cfg["direct_pinned_service"]
        node_options = cfg.get("direct_node_options", "")
        restart_services = cfg.get("restart_services_after_checkpoint", False)
        # Keep the client on core 0 and place the requested service on the
        # measured core; the companion service uses the other isolated core.
        node_cpu = cpu if pinned_service == "NODE" else 2
        nginx_cpu = cpu if pinned_service == "NGINX" else 2
        atomic_service_checkpoint = ""
        if not args.nodeapp_skip_service_checkpoint:
            atomic_service_checkpoint = (
                f"if ! sudo taskset --cpu-list 0 timeout 20s env GOGC=1000 /{home}/http-client "
                f"-url {test_ip} -c {warmup_conc} -n {n_invocations} -w 2 -warmup-only -v; then\n"
                "  echo 'NODEAPP_ATOMIC_WARMUP_FAILED'\n"
                "  cat /home/gem5/nodeapp-direct.log /home/gem5/nginx-direct.log\n"
                "  m5 fail 9\n"
                "  exit 1\n"
                "fi\n"
                "m5 fail 5 ## checkpoint Atomic services after real HTTP warmup\n\n"
            )
        direct_service_start = (
            "echo 'SIMPOINT_NODEAPP_START_NODE'\n"
            f"sudo taskset --cpu-list {node_cpu} chroot /home/gem5/nodeapp-rootfs /bin/sh -c "
            f"'cd /usr/src/app && exec /usr/local/bin/node {node_options} ./bin/www' "
            ">/home/gem5/nodeapp-direct.log 2>&1 &\n"
            "NODE_PID=$!\n"
            "echo 'SIMPOINT_NODEAPP_START_NGINX'\n"
            f"sudo taskset --cpu-list {nginx_cpu} chroot /home/gem5/nginx-rootfs /usr/sbin/nginx -g 'daemon off;' "
            ">/home/gem5/nginx-direct.log 2>&1 &\n"
            "NGINX_PID=$!\n"
            "if ! kill -0 $NODE_PID 2>/dev/null; then\n"
            "  echo 'NODEAPP_NODE_START_FAILED'\n"
            "  cat /home/gem5/nodeapp-direct.log\n"
            "  exit 1\n"
            "fi\n"
            "echo 'SIMPOINT_NODEAPP_SERVICES_STARTED'\n"
        )
        restart_after_checkpoint = ""
        if restart_services:
            restart_after_checkpoint = (
                "sudo kill $NODE_PID $NGINX_PID || true\n"
                "wait $NODE_PID $NGINX_PID 2>/dev/null || true\n"
                "m5 fail 4 ## checkpoint rootfs after KVM service validation\n\n"
                f"{direct_service_start}"
                f"if ! sudo taskset --cpu-list 0 timeout 20s env GOGC=1000 /{home}/http-client "
                f"-url {test_ip} -c {warmup_conc} -n {n_invocations} -w 2 -warmup-only -v; then\n"
                "  echo 'NODEAPP_ATOMIC_WARMUP_FAILED'\n"
                "  cat /home/gem5/nodeapp-direct.log /home/gem5/nginx-direct.log\n"
                "  m5 fail 9\n"
                "  exit 1\n"
                "fi\n"
            )
        else:
            restart_after_checkpoint = "m5 fail 4 ## checkpoint running direct services after real HTTP warmup\n\n"
        client_command = (
            "# Docker is used only under KVM to materialize the two images. "
            "The checkpoint itself contains ordinary processes and ext4 files.\n"
            "sudo timeout 60s systemctl start containerd.service docker.service || true\n"
            "for i in $(seq 1 60); do sudo docker info >/dev/null 2>&1 && break; sleep 1; done\n"
            f"sudo docker compose -f /{home}/{dcfile} up -d\n"
            "sleep 10\n"
            "sudo rm -rf /home/gem5/nodeapp-rootfs /home/gem5/nginx-rootfs\n"
            "sudo mkdir -p /home/gem5/nodeapp-rootfs /home/gem5/nginx-rootfs\n"
            "sudo docker export nodeapp | sudo tar -C /home/gem5/nodeapp-rootfs -xf -\n"
            "sudo docker export nginx | sudo tar -C /home/gem5/nginx-rootfs -xf -\n"
            "sudo chroot /home/gem5/nodeapp-rootfs /usr/local/bin/node --version || exit 1\n"
            "sudo sed -i 's/proxy_pass http:\/\/nodeapp:3000;/proxy_pass http:\/\/127.0.0.1:3000;/' "
            "/home/gem5/nginx-rootfs/etc/nginx/conf.d/default.conf\n"
            "sudo sed -i '/^server {/a\\    listen 9999;' "
            "/home/gem5/nginx-rootfs/etc/nginx/conf.d/default.conf\n"
            "sudo chroot /home/gem5/nginx-rootfs /usr/sbin/nginx -t || exit 1\n"
            f"sudo docker compose -f /{home}/{dcfile} down --timeout 10 --remove-orphans\n"
            "sudo timeout 30s systemctl stop docker.service docker.socket containerd.service || true\n"
            f"{direct_service_start}"
            # Atomic warms cleanly started services, then its shell owns the
            # service checkpoint boundary. The final restore uses a fresh
            # client, so no client-side HTTP connection crosses a checkpoint.
            f"if ! sudo taskset --cpu-list 0 timeout 20s env GOGC=1000 /{home}/http-client "
            f"-url {test_ip} -c {warmup_conc} -n {n_invocations} -w 2 -warmup-only -v; then\n"
            "  echo 'NODEAPP_WARMUP_FAILED'\n"
            "  cat /home/gem5/nodeapp-direct.log /home/gem5/nginx-direct.log\n"
            "  m5 fail 9\n"
            "  exit 1\n"
            "fi\n"
            f"{restart_after_checkpoint}"
            f"{atomic_service_checkpoint}"
            f"sudo taskset --cpu-list 0 env GOGC=1000 /{home}/http-client "
            f"-url {test_ip} -c {conc} -n {direct_measurements} -w 0 -delay {direct_delay} -v || exit 1\n"
            "sudo kill $NODE_PID $NGINX_PID || true"
        )
    elif cfg.get("clean_checkpoint", False):
        client_command = (
            f"sudo GOGC=1000 /{home}/http-client -f /{home}/{urlfile} "
            f"-url {test_ip} -c {conc} -n {n_invocations} -w {n_warming} -v -warmup-only\n\n"
            f"sudo docker compose -f /{home}/{dcfile} down --timeout 10 --remove-orphans\n"
            f"sudo timeout 30s systemctl stop docker.service docker.socket containerd.service || true\n"
            f"m5 fail 4 ## take clean Docker checkpoint\n\n"
            f"sudo timeout 60s systemctl start containerd.service docker.service || true\n"
            f"for i in $(seq 1 60); do sudo docker info >/dev/null 2>&1 && break; sleep 1; done\n"
            f"sudo timeout 60s docker compose -f /{home}/{dcfile} up -d\n"
            f"sleep 10\n"
            f"sudo GOGC=1000 /{home}/http-client -f /{home}/{urlfile} "
            f"-url {test_ip} -c {conc} -n {n_invocations} -w 0 -v"
        )
    else:
        client_command = (
            f"sudo GOGC=1000 /{home}/http-client -f /{home}/{urlfile} "
            f"-url {test_ip} -c {conc} -n {n_invocations} -w {n_warming} -m5ops -v"
        )
    return f"""
#!/bin/bash

## Define the image name of your function.

# We use the 'm5 exit' magic instruction to indicate the
# python script where in workflow the system currently is.

m5 --addr=0x10010000 exit ## 1: BOOTING complete

## Spin up Container
echo "Start the container..."
sudo docker compose -f /{home}/{dcfile} up -d
sudo docker compose -f /{home}/{dcfile} up -d
m5 --addr=0x10010000 exit ## 2: Started container

echo "Pin {container} container to core {cpu}"
sudo docker update {container} --cpuset-cpus {cpu}
sleep 30

sleep 5
m5 --addr=0x10010000 exit ## 3: Pinned container


# The client either checkpoints at its m5 boundary or, for Nodeapp, first
# removes Docker state so the atomic restore starts the service from scratch.
{client_command}



taskset --cpu-list 0 m5 exit ## 4: Stop client
# -------------------------------------------


## Stop container
sudo docker compose -f /{home}/{dcfile} down
taskset --cpu-list 0 m5 exit ## 5: Container stop


## exit the simulations
taskset --cpu-list 0 m5 exit ## 6: Test done

"""



svr_workloads.update({
    "nodeapp": {
        "runscript": writeRunScript,
        "urlfile": "nodeapp.urls.tmpl",
        "dcfile": "dc-nodeapp.yaml",
        "container": "nodeapp",
        "invocations": 200,
        "direct_measurements": 200,
        "direct_concurrency": 2,
        "direct_warmup_concurrency": 1,
        "direct_delay_us": 1000,
        "restart_services_after_checkpoint": True,
        "warming": 5000,
        "direct_services": True,
        "checkpoint_and_exit": True,
        "direct_pinned_service": "NODE",
        "direct_unpinned_service": "NGINX",
        "direct_node_options": "--noenable_avx --noenable_avx2 --noenable_fma3",
    },
    "nodeapp-nginx": {
        "runscript": writeRunScript,
        "urlfile": "nodeapp.urls.tmpl",
        "dcfile": "dc-nodeapp.yaml",
        "container": "nginx",
        "invocations": 200,
        "direct_measurements": 200,
        "direct_concurrency": 2,
        "direct_warmup_concurrency": 1,
        "direct_delay_us": 1000,
        "restart_services_after_checkpoint": True,
        "warming": 5000,
        "direct_services": True,
        "checkpoint_and_exit": True,
        "direct_pinned_service": "NGINX",
        "direct_unpinned_service": "NODE",
        "direct_node_options": "--noenable_avx --noenable_avx2 --noenable_fma3",
    },
    "mediawiki": {
        "runscript": writeRunScript,
        "urlfile": "mediawiki.urls.tmpl",
        "dcfile": "dc-mediawiki.yaml",
        "container": "wiki",
        "invocations": 200,
        "warming": 5000,
    },
    "mediawiki-nginx": {
        "runscript": writeRunScript,
        "urlfile": "mediawiki.urls.tmpl",
        "dcfile": "dc-mediawiki.yaml",
        "container": "nginx",
        "invocations": 200,
        "warming": 5000,
    },
})


def writeCheckpointRestoreRunScript(_cfg, _cpu=1):
    """Minimal readfile for checkpoints that already contain a live guest.

    The paper's x86 checkpoints include the application state at the restore
    boundary.  These workloads must not launch a second application instance;
    the readfile is only needed to satisfy X86Board's workload interface.
    """
    return "#!/bin/bash\n"


# The paper includes these checkpoints, while the server benchmark runner does
# not have native guest launch scripts for them.  They are restored directly.
svr_workloads.update({
    "dacapo-xalan": {"runscript": writeCheckpointRestoreRunScript},
    "renaissance-dotty": {"runscript": writeCheckpointRestoreRunScript},
    "speedometer2.0": {"runscript": writeCheckpointRestoreRunScript},
})







### Fleetbench ###################################################################


def writeFleetbenchRunScript(cfg, cpu=1):
    workload = cfg["cmd"]
    options = cfg["options"]
    conc = 2
    # home = "root"
    home = "home/gem5"
    return f"""
#!/bin/bash

## Define the image name of your function.

# We use the 'm5 exit' magic instruction to indicate the
# python script where in workflow the system currently is.

m5 --addr=0x10010000 exit ## 1: BOOTING complete

sleep 3

taskset -c {cpu} {workload} {options} &
PID=$!

sleep 1
m5 fail 4 ## take checkpoint


wait $PID


sleep 5

## exit the simulations
m5 exit ## 6: Test done

"""

FLEETBENCH_BUILD_BASE="/home/gem5/fleetbench/bazel-bin/fleetbench"

svr_workloads.update({

    "proto": {
        "runscript": writeFleetbenchRunScript,
        "cmd" : f"{FLEETBENCH_BUILD_BASE}/proto/proto_benchmark.runfiles/_main/fleetbench/proto/proto_benchmark",
        "options" : "--benchmark_min_time=30s",
    },
    "swissmap": {
        "runscript": writeFleetbenchRunScript,
        "cmd" : f"{FLEETBENCH_BUILD_BASE}/swissmap/swissmap_benchmark.runfiles/_main/fleetbench/swissmap/swissmap_benchmark",
        "options" : "--benchmark_min_time=30s",
    },
    "libc": {
        "runscript": writeFleetbenchRunScript,
        "cmd" : f"{FLEETBENCH_BUILD_BASE}/libc/mem_benchmark.runfiles/_main/fleetbench/libc/mem_benchmark",
        "options" : f"--benchmark_min_time=1s --L1_data_size={32*1024} --L2_size={512*1024} --L3_size {512*1024}",
    },
    "tcmalloc": {
        "runscript": writeFleetbenchRunScript,
        "cmd" : f"{FLEETBENCH_BUILD_BASE}/tcmalloc/empirical_driver.runfiles/_main/fleetbench/tcmalloc/empirical_driver",
        "options" : "--benchmark_min_time=1s",
    },
    "compression": {
        "runscript": writeFleetbenchRunScript,
        "cmd" : f"{FLEETBENCH_BUILD_BASE}/compression/compression_benchmark.runfiles/_main/fleetbench/compression/compression_benchmark",
        "options" : "--benchmark_min_time=1s",
    },
    "compression-weird": {
        "runscript": writeFleetbenchRunScript,
        "cmd" : f"{FLEETBENCH_BUILD_BASE}/compression/compression_benchmark.runfiles/_main/fleetbench/compression/compression_benchmark",
        "options" : "--benchmark_min_time=1s",
    },
    "hashing": {
        "runscript": writeFleetbenchRunScript,
        "cmd" : f"{FLEETBENCH_BUILD_BASE}/hashing/hashing_benchmark.runfiles/_main/fleetbench/hashing/hashing_benchmark",
        "options" : f"--benchmark_min_time=1s --L1_data_size {32*1024} --L2_size {512*1024} --L3_size {512*1024}",
    },
    "stl": {
        "runscript": writeFleetbenchRunScript,
        "cmd" : f"{FLEETBENCH_BUILD_BASE}/stl/cord_benchmark.runfiles/_main/fleetbench/stl/cord_benchmark",
        "options" : "--benchmark_min_time=30s",
    },

})



### Verilator ###################################################################


def writeVerilatorRunScript(cfg, cpu=1):
    # home = "root"
    home = "home/gem5"
    return f"""
#!/bin/bash

## Define the image name of your function.

# We use the 'm5 exit' magic instruction to indicate the
# python script where in workflow the system currently is.

m5 --addr=0x10010000 exit ## 1: BOOTING complete

sleep 3

taskset -c {cpu} /{home}/Variane_testharness /{home}/dhrystone.riscv &
PID=$!

sleep 20
m5 fail 4 ## take checkpoint


wait $PID

## exit the simulations
m5 exit ## 6: Test done

"""


svr_workloads.update({

    "verilator": {
        "runscript": writeVerilatorRunScript,
    },
})









### Java Apps ###################################################################


def writeJavaAppRunScript(cfg, cpu=1):
    # home = "root"
    home = cfg["wkdir"] if "wkdir" in cfg else "/home/gem5"
    wl = cfg["workload"]
    wlarg = f"{cfg['workload-arg']} {wl}" if "workload-arg" in cfg else wl
    java_home = cfg["java_home"] if "java_home" in cfg else "/usr/bim/java"
    java_bin_dir = java_home.rsplit("/", 1)[0]
    jcmd = f"{java_bin_dir}/jcmd"
    java_options = "-XX:UseAVX=0"
    if cfg.get("benchbase", False):
        java_options = benchbase_jvm_options()
    fresh_c2_after_restore = (
        cfg.get("benchbase", False)
        and args.benchbase_jit_mode == "c2"
        and args.java_c2_debug
    )
    fresh_restore_sequence = ""
    fresh_benchbase_args = cfg.get("args", "")
    if fresh_c2_after_restore:
        fresh_benchbase_args = (
            fresh_benchbase_args
            .replace("--create=true", "--create=false")
            .replace("--load=true", "--load=false")
        )
        fresh_restore_sequence = f"""
echo "Starting a fresh C2 JVM after checkpoint restore."
kill -KILL "$BMPID" 2>/dev/null || true
wait "$BMPID" 2>/dev/null || true
: > /tmp/{wl}.log
FRESH_CMD="{java_home} $JAVA_OPTIONS -jar {cfg["jarfile"]} {wlarg} {fresh_benchbase_args}"
taskset --cpu-list {cpu} $FRESH_CMD > /tmp/{wl}.log 2>&1 &
BMPID=$!
i=0
while true; do
    if grep -q '{cfg["match_string"]}' /tmp/{wl}.log; then
        echo "Fresh C2 JVM reached the workload boundary."
        break
    fi
    sleep 1
    i=$((i + 1))
    if [ $i -gt 60 ]; then
        cat /tmp/{wl}.log
        echo "WORKLOAD_FAILED: fresh C2 JVM did not reach the workload boundary"
        m5 fail 9
        exit 9
    fi
done
"""
    checkpoint_boundary = args.java_checkpoint_boundary
    diagnostics_enabled = args.java_c2_debug or checkpoint_boundary == "drained"
    debug_setup = ""
    debug_before_checkpoint = ""
    debug_after_checkpoint = ""
    debug_on_failure = ""
    if diagnostics_enabled:
        debug_setup = f"""
JCMD=\"{jcmd}\"
DEBUG_DIR=\"/tmp/{wl}.jvm-debug\"
mkdir -p \"$DEBUG_DIR\"

write_debug_artifact() {{
    local source=$1 destination=$2
    [ -f \"$source\" ] && m5 writefile \"$source\" \"$destination\" || true
}}

capture_jvm_diagnostics() {{
    local phase=$1 command destination
    destination="$DEBUG_DIR/${{phase}}.VM.flags.log"
    timeout 10s "$JCMD" "$BMPID" VM.flags -all >"$destination" 2>&1 || true
    write_debug_artifact "$destination" "jvm-debug-{wl}-${{phase}}.VM.flags.log"
    for command in Compiler.queue Compiler.codecache Compiler.directives_print; do
        destination=\"$DEBUG_DIR/${{phase}}.${{command}}.log\"
        timeout 10s \"$JCMD\" \"$BMPID\" \"$command\" >\"$destination\" 2>&1 || true
        write_debug_artifact \"$destination\" \"jvm-debug-{wl}-${{phase}}.${{command}}.log\"
    done
    # Thread.print can wait on a suspended JVM and hold the guest shell
    # indefinitely. Enable it explicitly when a thread dump is required.
    if [ \"${{JVM_DEBUG_THREAD_DUMP:-0}}\" = 1 ]; then
        destination=\"$DEBUG_DIR/${{phase}}.Thread.print.log\"
        timeout 10s \"$JCMD\" \"$BMPID\" Thread.print -l >\"$destination\" 2>&1 || true
        write_debug_artifact \"$destination\" \"jvm-debug-{wl}-${{phase}}.Thread.print.log\"
    fi
}}

capture_jvm_failure_artifacts() {{
    local artifact
    capture_jvm_diagnostics failure
    for artifact in \"{home}\"/hs_err_pid*.log \"{home}\"/replay_pid*.log; do
        [ -f \"$artifact\" ] || continue
        write_debug_artifact \"$artifact\" \"jvm-debug-{wl}-$(basename \"$artifact\")\"
    done
}}
"""
        debug_before_checkpoint = "capture_jvm_diagnostics pre-checkpoint\n"
        debug_after_checkpoint = "capture_jvm_diagnostics post-restore\n"
        debug_on_failure = "capture_jvm_failure_artifacts\n"

    if checkpoint_boundary == "active":
        checkpoint_sequence = "m5 fail 4 ## take checkpoint\n"
    else:
        drain_before_checkpoint = ""
        reenable_after_checkpoint = ""
        if checkpoint_boundary == "drained":
            # The drained path captures before re-enabling C2. Do not emit a
            # second post-restore capture from the common path below.
            debug_after_checkpoint = ""
            drain_before_checkpoint = f"""C2_DRAIN_DIRECTIVES=\"$DEBUG_DIR/c2-drain-directives.json\"
printf '%s\\n' '[ {{ match: "*.*", c2: {{ Exclude: true }} }} ]' >\"$C2_DRAIN_DIRECTIVES\"
if ! \"$JCMD\" \"$BMPID\" Compiler.directives_add \"$C2_DRAIN_DIRECTIVES\" >\"$DEBUG_DIR/compiler-directives-add.log\" 2>&1; then
    cat \"$DEBUG_DIR/compiler-directives-add.log\"
    echo \"WORKLOAD_FAILED: unable to exclude C2 compilation\"
    m5 fail 9
    exit 9
fi
write_debug_artifact \"$C2_DRAIN_DIRECTIVES\" \"jvm-debug-{wl}-c2-drain-directives.json\"
write_debug_artifact \"$DEBUG_DIR/compiler-directives-add.log\" \"jvm-debug-{wl}-compiler-directives-add.log\"
sleep 30
capture_jvm_diagnostics compiler-drain-1
sleep 1
capture_jvm_diagnostics compiler-drain-2
"""
            reenable_after_checkpoint = f"""if ! \"$JCMD\" \"$BMPID\" Compiler.directives_clear >\"$DEBUG_DIR/compiler-directives-clear.log\" 2>&1; then
    cat \"$DEBUG_DIR/compiler-directives-clear.log\"
    echo \"WORKLOAD_FAILED: unable to re-enable C2 compilation\"
    m5 fail 9
    exit 9
fi
write_debug_artifact \"$DEBUG_DIR/compiler-directives-clear.log\" \"jvm-debug-{wl}-compiler-directives-clear.log\"
"""
            if fresh_c2_after_restore:
                # The replacement JVM already starts with C2 enabled; the
                # directive table belongs to the discarded checkpoint JVM.
                reenable_after_checkpoint = ""
        checkpoint_sequence = f"""{drain_before_checkpoint}if ! kill -STOP \"$BMPID\"; then
    echo \"WORKLOAD_FAILED: unable to suspend {wl} for checkpoint\"
    m5 fail 9
    exit 9
fi
sync
m5 fail 4 ## take checkpoint
if ! kill -CONT \"$BMPID\"; then
    echo \"WORKLOAD_FAILED: unable to resume {wl} after checkpoint\"
    m5 fail 9
    exit 9
fi
# Capture after any optional fresh-JVM replacement. Re-enabling C2 first can
# make the first post-restore diagnostic command hang inside HotSpot.
{reenable_after_checkpoint}"""
    return f"""
#!/bin/bash

## Define the image name of your function.

# We use the 'm5 exit' magic instruction to indicate the
# python script where in workflow the system currently is.

## 1: BOOTING complete
set -x

sleep 3

cd {home}

# KVM exposes host CPU features while creating this checkpoint. BenchBase
# normally uses C1; c2-debug explicitly overrides this for diagnosis.
JAVA_OPTIONS="{java_options}"
if ! {java_home} $JAVA_OPTIONS -version > /tmp/{wl}.flags.log 2>&1; then
    cat /tmp/{wl}.flags.log
    m5 writefile /tmp/{wl}.flags.log workload.log
    echo "WORKLOAD_FAILED: Java rejected the requested X86 compatibility flags"
    m5 fail 9
    exit 9
fi
CMD="{java_home} $JAVA_OPTIONS -jar {cfg["jarfile"]} {wlarg} {cfg["args"]}"

taskset --cpu-list {cpu} $CMD > /tmp/{wl}.log 2>&1 &
BMPID=$!

{debug_setup}

i=0
while true; do
    if grep -q '{cfg["match_string"]}' /tmp/{wl}.log; then
        echo "Found the match string in the log file."
        break
    fi
    sleep 1
    i=$((i+1))
    if [ $i -gt 10 ]; then
        cat /tmp/{wl}.log
        i=0
    fi
done

{debug_before_checkpoint}{checkpoint_sequence}{fresh_restore_sequence}{debug_after_checkpoint}

WORKLOAD_STATUS=0
wait "$BMPID" || WORKLOAD_STATUS=$?

m5 writefile /tmp/{wl}.log workload.log

if [ "$WORKLOAD_STATUS" -ne 0 ]; then
    {debug_on_failure}
    echo "WORKLOAD_FAILED: {wl} exited with status $WORKLOAD_STATUS"
    m5 fail 9
    exit "$WORKLOAD_STATUS"
fi

## exit the simulations
m5 exit ## 6: Test done

"""


## Dacapo BMs
DACAPO_BMS = [
    "cassandra",
    "h2",
    "h2o",
    "kafka",
    "luindex",
    "lusearch",
    "spring",
    "tomcat",
]


svr_workloads.update({
    f"dacapo-{bm}": {
        "runscript": writeJavaAppRunScript,
        "workload": bm,
        "jarfile": "dacapo.jar",
        "args": "-n 5",
        "match_string": f"{bm} starting =====",
        "java_home": JAVA11,
    } for bm in DACAPO_BMS
})



## Renaissance BMs -------------
RENAISSANCE_BMS = [
    "chirper",
    "http",
]

svr_workloads.update({
    f"renaissance-{bm}": {
        "runscript": writeJavaAppRunScript,
        "workload": f"finagle-{bm}",
        "jarfile": "renaissance.jar",
        "args": "-r 10",
        "match_string": "iteration 7 started ======",
        "java_home": JAVA11,
    } for bm in RENAISSANCE_BMS
})



## Benchbase BMs
BENCHBASE_BMS = [
    "tpcc",
    "tpch",
    "tatp",
    "wikipedia",
    "resourcestresser",
    "twitter",
    "epinions",
    "ycsb",
    "seats",
    "auctionmark",
    "chbenchmark",
    "voter",
    "sibench",
    "noop",
    "smallbank",
    "hyadapt",
    "otmetrics",
    "templated",
]


svr_workloads.update({
    f"benchbase-{bm}": {
        "runscript": writeJavaAppRunScript,
        "wkdir" : "/home/gem5/benchbase-mariadb",
        "workload": bm,
        "workload-arg" : "-b",
        "jarfile": "benchbase.jar",
        "args": f"-c config/mariadb/sample_{bm}_config.xml --create=true --load=true --execute=true",
        "match_string": "Warmup complete, starting measurements.",
        "java_home": JAVA21,
        "benchbase": True,
    } for bm in BENCHBASE_BMS
})

# These workloads do not emit BenchBase's generic warmup-complete message.
# TPC-H is a serial multi-phase workload, while NoOp begins its worker phase
# directly. CHBenchmark and Templated reuse the provisioned TPC-C dataset.
for bm in ("tpch", "tatp", "noop"):
    svr_workloads[f"benchbase-{bm}"]["match_string"] = "PHASE START"

for bm in ("chbenchmark", "templated"):
    svr_workloads[f"benchbase-{bm}"]["match_string"] = "PHASE START"
    svr_workloads[f"benchbase-{bm}"]["args"] = (
        f"-c config/mariadb/sample_{bm}_config.xml "
        "--create=false --load=false --execute=true"
    )
