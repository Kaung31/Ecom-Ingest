"""Modal deployment for Ecom-Ingest (build brief §3, §12 default GPU host).

Serves the SSE FastAPI app (server/sse_app.py) on a scale-to-zero GPU container:
GPU bills only while a request runs; the container sleeps after idle.

Deploy:   modal deploy deploy/modal_app.py
The web BFF then points ECOM_API_URL at the returned *.modal.run URL.

TODO(owner): create the Modal secret `anthropic` (ANTHROPIC_API_KEY), seed the
ChromaDB volume with the demo catalog, and confirm the GPU class / idle timeout.
"""
import subprocess
import time

import modal

app = modal.App("ecom-ingest")

# Persistent volume holding the seeded ChromaDB pricing catalog (the 96-item demo set).
catalog = modal.Volume.from_name("ecom-chroma", create_if_missing=True)
CHROMA_DIR = "/data/metadata_db"

VLM_TAG = "qwen2.5vl:7b"

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("curl", "libgl1", "libglib2.0-0")
    # Ollama for the local Qwen2.5-VL vision model.
    .run_commands("curl -fsSL https://ollama.com/install.sh | sh")
    .pip_install_from_requirements("deploy/requirements-serve.txt")
    # Bake the VLM into the image so cold starts don't pull 6GB each time.
    .run_commands(
        "ollama serve & sleep 5 && ollama pull " + VLM_TAG,
        gpu="a10g",
    )
    # The installable package + app code.
    .add_local_dir("src", "/app/src", copy=True)
    .add_local_dir("server", "/app/server", copy=True)
    .add_local_dir("prompts", "/app/prompts", copy=True)
    .pip_install("-e", "/app")
)


@app.function(
    image=image,
    gpu="a10g",
    volumes={"/data": catalog},
    secrets=[modal.Secret.from_name("anthropic")],
    min_containers=0,            # scale to zero
    scaledown_window=120,        # sleep ~2 min after the last request
    timeout=600,
)
@modal.concurrent(max_inputs=4)
@modal.asgi_app()
def fastapi_app():
    # Start Ollama inside the container and wait for it to be ready.
    subprocess.Popen(["ollama", "serve"])
    for _ in range(30):
        try:
            subprocess.run(["ollama", "list"], check=True, capture_output=True, timeout=3)
            break
        except Exception:  # noqa: BLE001
            time.sleep(1)

    import os

    os.environ.setdefault("CHROMA_PATH", CHROMA_DIR)
    from server.sse_app import app as sse_app

    return sse_app
