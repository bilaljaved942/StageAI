# Troubleshooting

| Problem | Fix |
| --- | --- |
| Browser didn't open | Open http://127.0.0.1:5174 yourself. If the port is busy, use `launch -Port 5175` or `./launch.sh --port 5175`. |
| "StageAI is not set up yet" | Run `setup.ps1` or `./setup.sh`. |
| The 3D view is blank | WebGL is disabled. Turn on hardware acceleration in Chrome or Edge settings. |
| "The file is named .jpg but contains PNG data" | Rename the file to its real type, or re-export it as JPG. |
| "The image is damaged or incomplete" | The file is truncated. Export or copy it again. |
| Photo upload is over 25 MB or 30 megapixels | Export a smaller JPG (around 4000 px on the long side is plenty). |
| Floor outline turns red | Corners must go 1 back-left, 2 back-right, 3 front-right, 4 front-left, without crossing and without inward corners. |
| The floor texture looks stretched | Expected for guided layout: furniture in the photo is flattened onto the floor. Put corners on the floor, not on furniture tops. |
| Furniture won't move past a wall | *Keep inside room* is on. Turn it off, or enlarge the room. |
| "Bigger than the room" | StageAI never squashes furniture. Resize it or enlarge the room. |
| A door or window doesn't cut the wall | By design, markers don't cut holes in walls. |
| GLB import: "external buffer/texture" | Export a single self-contained `.glb` with textures embedded, not `.gltf` + `.bin`. |
| GLB import: "requires Draco/KTX2" | Re-export without mesh or texture compression. |
| GLB import: scene size is wrong | Set *metres per source unit*. For WorldBuilder, use `estimated_metric_scale` from `3d_models/layout.json`. |
| WorldBuilder AI option is greyed out | Open the hardware panel. It lists every missing requirement (OS, GPU/VRAM, `STAGEAI_WB_PYTHON`, checkpoints). See GPU.md. |
| AI job `vlm_failed` | Start `vlm_server/server.py` in the upstream VLM environment and check `WORLDBUILDER_VLM_URL`. |
| AI job `gpu_oom` | Close other GPU apps, set `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`, or try medium quality. |
| Job shows `interrupted` | The app restarted mid-job. Start processing again; the original photo is still there. |
| "Cross-origin requests are not allowed" | Open the app at the same address it serves from (`127.0.0.1:<port>`). Other sites can't change your projects. |

Logs: the server prints to its terminal. WorldBuilder output goes to `data/<project-id>/pipeline.log`.
