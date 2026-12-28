"""Fixed device program; invoked in a short-lived user service, not imported by the client."""
import ctypes as c
import fcntl
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import time

HIP = b'''
extern "C" __global__ void residual(double *x, double *y, unsigned n) {
    unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i < n) {
        double d = x[i] - y[i];
        x[i] = d * d;
    }
}
'''
PTX = b'''
.version 7.0
.target sm_80
.address_size 64
.visible .entry residual(.param .u64 x, .param .u64 y, .param .u32 n) {
    .reg .pred p;
    .reg .b32 i, t, b, count;
    .reg .b64 a, z, offset;
    .reg .f64 u, v;
    mov.u32 t, %tid.x;
    mov.u32 b, %ctaid.x;
    mad.lo.u32 i, b, 128, t;
    ld.param.u32 count, [n];
    setp.ge.u32 p, i, count;
    @p bra done;
    ld.param.u64 a, [x];
    ld.param.u64 z, [y];
    mul.wide.u32 offset, i, 8;
    add.u64 a, a, offset;
    add.u64 z, z, offset;
    ld.global.f64 u, [a];
    ld.global.f64 v, [z];
    sub.rn.f64 u, u, v;
    mul.rn.f64 u, u, u;
    st.global.f64 [a], u;
done:
    ret;
}
'''


def check(function, *args):
    error = function(*args)
    if error:
        raise RuntimeError(f'{function.__name__}: {error}')


def compile_hip(source=HIP):
    rtc = c.CDLL('libhiprtc.so')
    program = c.c_void_p()
    check(rtc.hiprtcCreateProgram, c.byref(program), source, b'residual.hip', 0, None, None)
    flags = (c.c_char_p * 1)(b'--offload-arch=gfx1151')
    if rtc.hiprtcCompileProgram(program, 1, flags):
        size = c.c_size_t()
        check(rtc.hiprtcGetProgramLogSize, program, c.byref(size))
        log = c.create_string_buffer(size.value)
        check(rtc.hiprtcGetProgramLog, program, log)
        raise RuntimeError(log.value[:1024])
    size = c.c_size_t()
    check(rtc.hiprtcGetCodeSize, program, c.byref(size))
    code = c.create_string_buffer(size.value)
    check(rtc.hiprtcGetCode, program, code)
    check(rtc.hiprtcDestroyProgram, c.byref(program))
    return code


class Deferred(SystemExit):
    """Only raised before a device launch."""


def admit(hip):
    available = int(Path('/proc/meminfo').read_text().split('MemAvailable:')[1].split()[0])
    if available < (10 * 1024 + 512) * 1024:
        raise Deferred('insufficient RAM headroom')
    if hip:
        # Owl shares the Radeon. Missing or ambiguous telemetry is not a veto.
        try:
            sensor, = Path('/sys/class/drm').glob('card[0-9]*/device/gpu_busy_percent')
            busy = int(sensor.read_text())
        except (OSError, ValueError):
            return available, None
        return available, busy if 0 <= busy <= 100 else None
    busy = int(subprocess.check_output(['/usr/sbin/nvidia-smi', '-i', '0',
               '--query-gpu=utilization.gpu', '--format=csv,noheader,nounits']))
    if not 0 <= busy < 70:
        raise Deferred(f'GPU busy: {busy}%')
    return available, busy


def compute(backend, inputs, delay, expected, revision=None):
    hip = backend == 'hip'
    if socket.gethostname().split('.')[0] != ('owl' if hip else 'falcon'):
        raise SystemExit('wrong host')
    group = Path('/sys/fs/cgroup') / Path('/proc/self/cgroup').read_text().strip().split('::/')[1]
    if (group / 'memory.max').read_text().strip() != str(512 << 20) or (group / 'memory.swap.max').read_text().strip() != '0':
        raise SystemExit('missing memory controls')
    lock = open(f'/run/user/{os.getuid()}/star-lab-gpu.lock', 'a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise Deferred('GPU job already active')
    _, pairs = inputs()
    time.sleep(delay)
    start = time.monotonic()
    initial, _ = admit(hip)
    name = c.create_string_buffer(256)
    dev = c.c_int()
    context = c.c_void_p()
    if hip:
        api = c.CDLL('libamdhip64.so')
        check(api.hipSetDevice, 0)
        # ROCm 6 property ABI: first field is name[256], gcnArchName is NUL terminated.
        props = c.create_string_buffer(8192)
        check(api.hipGetDevicePropertiesR0600, props, 0)
        name.value = props.value
        if b'8060S' not in name.value or b'gfx1151' not in props.raw.split(b'\0'):
            raise SystemExit('expected Radeon 8060S gfx1151')
        code = compile_hip(Path(__file__).with_name('sheet.cu').read_bytes()) if revision else compile_hip()
        arch = 'gfx1151'
    else:
        api = c.CDLL('libcuda.so.1')
        check(api.cuInit, 0)
        major, minor = c.c_int(), c.c_int()
        check(api.cuDeviceGet, c.byref(dev), 0)
        check(api.cuDeviceGetName, name, len(name), dev)
        check(api.cuDeviceComputeCapability, c.byref(major), c.byref(minor), dev)
        arch = f'sm_{major.value}{minor.value}'
        if name.value != b'NVIDIA GeForce RTX 4060' or arch != 'sm_89':
            raise SystemExit('expected RTX 4060 sm_89')
        check(api.cuDevicePrimaryCtxRetain, c.byref(context), dev)
        check(api.cuCtxSetCurrent, context)
        code = Path(__file__).with_name('sheet.ptx').read_bytes() if revision else PTX

    if expected and arch != expected:
        raise SystemExit(f'device mismatch: got {arch}, expected {expected}')

    def call(suffix, *args):
        check(getattr(api, ('hip' if hip else 'cu') + suffix), *args)

    free, total = c.c_size_t(), c.c_size_t()
    call('MemGetInfo' if hip else 'MemGetInfo_v2', c.byref(free), c.byref(total))
    if free.value < 2 << 30:
        raise Deferred('insufficient device memory')
    module, kernel, stream = c.c_void_p(), c.c_void_p(), c.c_void_p()
    call('ModuleLoadData', c.byref(module), code)
    call('ModuleGetFunction', c.byref(kernel), module, revision.encode() if revision else b'residual')
    least, greatest = c.c_int(), c.c_int()
    call('DeviceGetStreamPriorityRange' if hip else 'CtxGetStreamPriorityRange', c.byref(least), c.byref(greatest))
    call('StreamCreateWithPriority', c.byref(stream), 0, least)
    if revision:
        vertices, rows = pairs
        n = len(rows)//20
        x = (c.c_double * len(rows))(*rows)
        y = (c.c_double * (3*vertices + (4 if revision == 'sheet2' else 3)*n))()
    else:
        n = len(pairs)
        x, y = [(c.c_double * n)(*values) for values in zip(*pairs)]
    events = [c.c_void_p(), c.c_void_p()]
    for event in events:
        call('EventCreateWithFlags' if hip else 'EventCreate', c.byref(event), 0)
    a, b = c.c_void_p(), c.c_void_p()
    upload = 0.0
    for dest, src in [(a, x), (b, y)]:
        size = c.c_size_t(c.sizeof(src))
        call('Malloc' if hip else 'MemAlloc_v2', c.byref(dest), size)
        before = time.monotonic()
        if hip:
            call('Memcpy', dest, src, size, 1)
        else:
            call('MemcpyHtoD_v2', dest, src, size)
        upload += time.monotonic()-before
    count = c.c_uint(n)
    args = (c.c_void_p * 3)(*[c.addressof(v) for v in (a, b, count)])
    ram, busy = admit(hip)
    setup = time.monotonic()-start-upload
    call('EventRecord', events[0], stream)
    call('ModuleLaunchKernel' if hip else 'LaunchKernel', kernel, (n+127)//128, 1, 1, 128, 1, 1, 0, stream, args, None)
    call('EventRecord', events[1], stream)
    call('StreamSynchronize', stream)
    elapsed = c.c_float()
    call('EventElapsedTime', c.byref(elapsed), *events)
    for event in events:
        call('EventDestroy' if hip else 'EventDestroy_v2', event)
    target, source = (y, b) if revision else (x, a)
    before = time.monotonic()
    if hip:
        call('Memcpy', target, source, size, 2)
    else:
        call('MemcpyDtoH_v2', target, source, size)
    download = time.monotonic()-before
    for pointer in (a, b):
        call('Free' if hip else 'MemFree_v2', pointer)
    call('StreamDestroy', stream)
    call('ModuleUnload', module)
    if not hip:
        check(api.cuDevicePrimaryCtxRelease_v2, dev)
    if revision:
        stats = dict(line.split() for line in (group / 'cpu.stat').read_text().splitlines())
        return print(json.dumps(dict(device=name.value.decode(), arch=arch, backend=backend, gpu_busy_pct=busy,
                                     initial_kib=initial, tree_peak_bytes=int((group / 'memory.peak').read_text()),
                                     available_kib=ram, free_device_bytes=free.value, buffer_bytes=c.sizeof(x)+c.sizeof(y),
                                     priority=least.value, solver=revision, values=list(y), gpu_ms=elapsed.value,
                                     setup_s=setup, h2d_s=upload, d2h_s=download, elements=n, vertices=vertices,
                                     worker_tree_cpu_s=(int(stats['user_usec'])+int(stats['system_usec']))/1e6), allow_nan=False))
    reference = [(u-v)*(u-v) for u, v in pairs]
    if not all(math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-24) for actual, expected in zip(x, reference)):
        raise SystemExit('device result mismatch')
    print(json.dumps(dict(device=name.value.decode(), arch=arch, backend=backend, gpu_busy_pct=busy,
                          initial_kib=initial, tree_peak_bytes=int((group / 'memory.peak').read_text()),
                          available_kib=ram, free_device_bytes=free.value, buffer_bytes=2*size.value,
                          priority=least.value, max_error=max(abs(u-v) for u,v in zip(x, reference)),
                          squared_residuals=list(x)), allow_nan=False))
