#!/bin/zsh
cd "${0:A:h}"
if [[ -n "$MIRIPS_PYTHON" ]]; then
  runtime="$MIRIPS_PYTHON"
elif [[ -x /opt/miniconda3/envs/mirips-v2-py312/bin/python ]]; then
  runtime=/opt/miniconda3/envs/mirips-v2-py312/bin/python
else
  runtime=python3
fi
if ! "$runtime" -c 'import tkinter,customtkinter,pypdf,defusedxml' ; then
  echo 'Python dependencies are missing. See README; nothing is installed automatically.'
  read 'pause?Press Enter: '
  exit 1
fi
PYTHONDONTWRITEBYTECODE=1 "$runtime" main.py
