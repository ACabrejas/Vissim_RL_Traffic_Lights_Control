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
# Build with --build-arg JUNCTIONRL_EXTRA=advanced for methods from sb3-contrib.
ARG JUNCTIONRL_EXTRA=experiment
RUN case "$JUNCTIONRL_EXTRA" in experiment|advanced) ;; *) echo 'JUNCTIONRL_EXTRA must be experiment or advanced' >&2; exit 2 ;; esac \
    && python -m pip install --no-cache-dir "torch>=2.6,<3" --index-url https://download.pytorch.org/whl/cpu \
    && python -m pip install --no-cache-dir ".[$JUNCTIONRL_EXTRA]" \
    && python -m pip check \
    && python -c "import sys; from importlib.util import find_spec; import torch; assert torch.version.cuda is None and torch.version.hip is None; assert torch.get_num_threads() == 1; assert (find_spec('sb3_contrib') is not None) == (sys.argv[1] == 'advanced'); print('CPU PyTorch', torch.__version__)" "$JUNCTIONRL_EXTRA" \
    && python -c "from importlib.resources import files; import junctionrl.sweep, rl_tsc; assert rl_tsc is junctionrl; assert files(junctionrl).joinpath('data', 'single_cross.net.xml').is_file(); assert files(junctionrl).joinpath('experiments', 'dashboard.html').is_file()" \
    && python -c "from junctionrl.experiments.presets import get_preset; from junctionrl.tempe_i744 import route_provenance; assert get_preset('tempe_i744')['environment']['decision_s'] == 1; assert route_provenance(50, 300)['scheduled'] == 263" \
    && python -c "from junctionrl.reconstruction import replay_capabilities; assert not replay_capabilities()['available']" \
    && junctionrl --help \
    && junctionrl-deploy --help \
    && python -I -c "from junctionrl.deployment.operator import BatchOperator" \
    && command -v tar && command -v gzip && command -v mktemp && command -v cp \
    && sumo --version \
    && netconvert --version

ARG SOURCE_REVISION=unknown
LABEL org.opencontainers.image.revision=$SOURCE_REVISION
WORKDIR /work
ENTRYPOINT ["python", "-m", "junctionrl.sweep"]
