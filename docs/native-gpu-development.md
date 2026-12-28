# Native GPU development

Use the existing `joy` login, an ordinary project directory and trusted code. Direct access is not a sandbox: projects under this UID share permissions. Keep private files out of experiments. No job format or service is involved.

On Owl, from a project with `step.hip`:

```sh
umask 077
hipcc --offload-arch=gfx1151 -O2 -g step.hip -o step
./step
```

For Falcon, use a fresh directory name for each project. From Owl with `step.cu`:

```sh
ssh falcon 'mkdir -m 700 ~/projects/cloth-trial'
scp step.cu falcon:projects/cloth-trial/
ssh falcon 'cd ~/projects/cloth-trial && nvcc -arch=sm_89 -O2 -lineinfo step.cu -o step && ./step'
ssh falcon 'cd ~/projects/cloth-trial && compute-sanitizer --error-exitcode 1 ./step'
```

Use native cubins on Falcon: the installed toolkit is newer than the driver's PTX support. For source debugging rebuild with `-G -g` and run `cuda-gdb ./step` interactively. On Owl check each HIP return code and try `AMD_SERIALIZE_KERNEL=3 ./step` to locate asynchronous failures. Never time debug builds as production runs.

On either machine use `python3 -m venv --system-site-packages .venv`, then `.venv/bin/python -m pip install --no-binary=:all: --no-build-isolation ./dependency` for local source with the build prerequisites available. Compile extensions using the same interpreter's headers and ABI. Keep inputs, binaries and checkpoints in the project; copy back only the files you need.

On Falcon, run `~/projects/warp-1.20.1/.venv/bin/python trial.py` from your own directory. Put kernels in a real Python file so Warp can inspect source. Use `import warp as wp`, `wp.init()`, `wp.config.cuda_output = 'cubin'`, and an explicit `device='cuda:0'` for arrays and launches. Call `wp.synchronize_device('cuda:0')` before reading results. The environment points to the source checkout at `~/projects/warp-1.20.1` (revision `74026ae841bef9dd2d33328078cd34da60c8ec2a`), built with `.venv/bin/python build_lib.py --no-standalone --no-use-libmathdx --cuda-path /opt/cuda -j 3`. MathDx and standalone CPU JIT are not included; use NumPy for CPU comparisons. For an independent virtualenv with NumPy, set `PYTHONPATH="$HOME/projects/warp-1.20.1"` just for the trial command.

Query device properties and free memory at runtime. Allocate buffers once, upload inputs, iterate in the same process and download results only when needed. Time context startup, compilation, transfers and compute separately. Use paired events on the working stream and synchronize the end event; for multiple streams synchronize all work before stopping the wall clock. Compare the final array with the CPU reference. For CPU budgets record user plus system seconds for the full process tree on each host, including waited-for children (Python `resource.getrusage` deltas for `RUSAGE_SELF` and `RUSAGE_CHILDREN`). Account for remote work on Falcon, not just the SSH client.

Inspect `nvidia-smi` on Falcon and `/sys/class/drm/card*/device/gpu_busy_percent` on Owl. Check memory and concurrent builds before scaling up. Use `nice -n 10` for background CPU work, keep kernels bounded, and checkpoint between batches. Use Ctrl-C in an interactive session or send TERM to your verified process on its execution host. Disconnecting SSH alone does not prove cancellation; confirm exit with `ps`. Do not reset a shared GPU.
