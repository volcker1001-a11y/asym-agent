#!/bin/bash
# Arranque del obrero Qwen4-35B-A3B (MoE) en llama.cpp para RTX A2000 (12 GB VRAM).
# Artefacto de Qwen 4 Ultra (mesa redonda, 8 dic 2026). Se ejecuta en la
# estación del operador; ajustar --n-gpu-layers según la VRAM libre real.
# Se asume cuantización Q4_K_M para ajustar el modelo base en memoria.

MODEL_PATH="./models/qwen4-35b-a3b-q4_k_m.gguf"
PORT=8081

# --n-gpu-layers 35: Descarga ~35 capas a la GPU (ajustar según VRAM libre, ~8-9 GB)
# --n-cpu-moe: Habilita la descarga de expertos no activos a RAM del sistema
# --ctx-size 4096: Contexto limitado para ahorrar memoria de activación

./llama-server \
  --model "$MODEL_PATH" \
  --n-gpu-layers 35 \
  --n-cpu-moe \
  --ctx-size 4096 \
  --port "$PORT" \
  --temp 0.0 \
  --top-p 0.9 \
  --alias "qwen-worker"
