"""List Gemini models that can output images (model names change often; check here first).

    GEMINI_API_KEY=... python scripts/list_gemini_models.py
"""

import os

from google import genai

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
for m in client.models.list():
    if "image" in m.name.lower():
        print(m.name, "|", m.display_name)
