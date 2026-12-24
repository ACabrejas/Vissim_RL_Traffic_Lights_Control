FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MPLBACKEND=Agg \
    RL_TSC_BACKEND=traci

# The Linux SUMO wheel links to OpenGL and X11 even for headless commands.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 libexpat1 libgl1 libx11-6 libxext6 libxrender1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/junctionrl
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY docs/install.md docs/
COPY src/ src/
RUN python -m pip install --no-cache-dir "torch>=2.6,<3" --index-url https://download.pytorch.org/whl/cpu \
    && python -m pip install --no-cache-dir ".[experiment]" \
    && python -m pip check \
    && python -c "from importlib.util import find_spec; import torch; assert torch.version.cuda is None and torch.version.hip is None; assert torch.get_num_threads() == 1; assert find_spec('sb3_contrib') is None; print('CPU PyTorch', torch.__version__)" \
    && python -c "from importlib.resources import files; import junctionrl.sweep, rl_tsc; assert rl_tsc is junctionrl; assert files(junctionrl).joinpath('data', 'single_cross.net.xml').is_file(); assert files(junctionrl).joinpath('experiments', 'dashboard.html').is_file()" \
    && python -c "from junctionrl.reconstruction import replay_capabilities; assert not replay_capabilities()['available']" \
    && sumo --version \
    && netconvert --version

WORKDIR /work
ENTRYPOINT ["python", "-m", "junctionrl.sweep"]
