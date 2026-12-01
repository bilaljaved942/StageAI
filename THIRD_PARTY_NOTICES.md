# Third-party notices

| Component | Version | License | Where |
| --- | --- | --- | --- |
| Three.js (three.module.js, OrbitControls, TransformControls, GLTFLoader, GLTFExporter, BufferGeometryUtils, TextureUtils) | 0.160.0 (r160) | MIT | `stageai/static/vendor/`, license in `THREE_LICENSE.txt`. Downloaded by `scripts/fetch_assets.py` from the npm registry; relative imports flattened for one directory. |
| WorldBuilder | 0.4.1 @ 2852e3b6a833465455d625608c9341cc5747374c | MIT (`upstream/WorldBuilder/LICENSE`) | `upstream/WorldBuilder/`, cloned unmodified by setup |
| WorldBuilder Blender extension | same checkout | **GPL-3.0** (`upstream/WorldBuilder/integrations/blender_worldbuilder/LICENSE`) | unmodified; StageAI does not use or link it |
| FastAPI, Starlette, Uvicorn, Pydantic, python-multipart, Pillow, NumPy, SciPy, trimesh, requests, python-dotenv | see `constraints.txt` | MIT / BSD / HPND / Apache-2.0 (per package) | installed into `.venv` |

## Ready-made furniture models (downloaded by setup, not in git)

`scripts/fetch_models.py` downloads the 64 furniture models listed in `stageai/catalog/models.json` from
[Poly Haven](https://polyhaven.com) into `stageai/static/models/`. All Poly Haven assets are **CC0 1.0** (public domain):
free for any use, no attribution required. Each model's authors are listed in the catalogue and shown in the app.

## Models (not included, not redistributed)

The AI room (`stageai/photo3d.py`, optional `requirements-photo3d.txt`) downloads two models from Hugging Face on first use:
**MoGe-2** `Ruicheng/moge-2-vitl-normal` (Microsoft, MIT) and **UperNet + ConvNeXt** `openmmlab/upernet-convnext-base` (OpenMMLab, MIT),
run with PyTorch (BSD-3) and transformers (Apache-2.0).

The AI furniture designer talks to **Groq** (cloud API, your own key) or **Ollama** (MIT, installed separately) running **Qwen3 8B** (Apache-2.0, pulled by you with `ollama pull qwen3:8b`).

Full AI reconstruction uses models that **you** download under their own terms:
Qwen3-VL (Qwen license, Hugging Face), SAM 3 (`facebook/sam3`, gated), SAM 3D Objects (gated), MoGe-2.
StageAI ships no weights and never downloads them.

## Test fixture (not included)

`scripts/fetch_test_scene.py` downloads the public WorldBuilder demo photo (credited on the demo to Spacejoy on Unsplash, Unsplash License) and its `scene_lite.glb` into a git-ignored folder, for local testing only.
