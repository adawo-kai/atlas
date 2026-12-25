import os

# Linear algebra here is small. Without this every process reserves buffers for each processor core, about 700 MB on a 16-thread computer.
for _name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_name, "1")
