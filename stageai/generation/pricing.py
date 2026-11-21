"""Price table used by the cost tracker.

These are estimates. Check current prices before quoting a client:
  Gemini: https://ai.google.dev/gemini-api/docs/pricing
  RunPod: https://www.runpod.io/pricing
"""

# USD per output image
GEMINI_PRICE_PER_IMAGE = {
    "gemini-2.5-flash-image": 0.039,         # "Nano Banana"
    "gemini-3-pro-image-preview": 0.134,     # "Nano Banana Pro", 1K/2K output
}
GEMINI_DEFAULT_PRICE = 0.05  # fallback for a model not in the table (flagged in meta)

# USD per GPU hour, for projecting the SDXL pipeline's cost on rented GPUs
GPU_PRICE_PER_HOUR = {
    "local-mac": 0.0,
    "runpod-rtx4090": 0.69,
    "runpod-a40": 0.40,
}
