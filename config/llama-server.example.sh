#!/usr/bin/env bash
# Servidor local del ejecutor: Qwen4-35B-A3B con llama.cpp (build del 3 dic 2026 o newer).
# Ajusta según tu VRAM. Requiere ~32 GB de RAM del sistema para el offload de expertos.

# --- 16 GB VRAM (p. ej. RTX 4060 Ti 16 GB, 4070 Ti Super, 5060 Ti 16 GB) ---
llama-server -hf unsloth/Qwen4-35B-A3B-GGUF:UD-IQ4_XS \
  -ngl 99 --n-cpu-moe 20 --moe-cache-mib 2048 --lazy-mode on \
  -ot per_layer_token_embd=CPU -c 32768 --temp 0 --host 127.0.0.1 --port 8080

# --- 8 GB VRAM (laptop): cuantización Q3_K, más capas de expertos a RAM ---
# llama-server -hf unsloth/Qwen4-35B-A3B-GGUF:Q3_K \
#   -ngl 99 --n-cpu-moe 28 --lazy-mode on -c 32768 --temp 0 --host 127.0.0.1 --port 8080

# --- 24 GB VRAM (RTX 4090): todo en GPU, sin offload ---
# llama-server -hf unsloth/Qwen4-35B-A3B-GGUF:Q4_K_M \
#   -ngl 99 -c 32768 --temp 0 --host 127.0.0.1 --port 8080

# El servidor expone una API compatible con OpenAI en http://127.0.0.1:8080/v1
# Temperatura 0: es la configuración que acertó 10/10 llamadas a herramientas en pruebas.
