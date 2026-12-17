#!/bin/zsh
# macOS: double-click to start the LAMINAX interface and open it in the browser. Close this window to stop it.
# Uses $LAMINAX_PYTHON if set, otherwise the "laminax" conda environment (see environment.yml).
cd "$(dirname "$0")"
PY="$LAMINAX_PYTHON"
if [[ -z "$PY" ]]; then
  for base in miniforge3 mambaforge miniconda3 anaconda3; do
    if [[ -x "$HOME/$base/envs/laminax/bin/python" ]]; then PY="$HOME/$base/envs/laminax/bin/python"; break; fi
  done
fi
if [[ -z "$PY" ]]; then
  echo "LAMINAX: no Python found. Create the environment (conda env create -f environment.yml) or set LAMINAX_PYTHON."
  read -k1
  exit 1
fi
(sleep 2; open "http://127.0.0.1:8765") &
exec "$PY" laminax.py gui
