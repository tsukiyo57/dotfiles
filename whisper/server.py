#!/usr/bin/env python3
"""
Whisper HTTP server for VS Code whisper-assistant extension.
Accepts POST /v1/audio/transcriptions (OpenAI-compatible) and POST /
Returns {"text": "..."} JSON.
"""
import os
import tempfile
import whisper
from flask import Flask, request, jsonify

app = Flask(__name__)
_model = None


def get_model():
    global _model
    if _model is None:
        name = os.environ.get("WHISPER_MODEL", "large-v3-turbo")
        device = os.environ.get("WHISPER_DEVICE", "cpu")
        print(f"[whisper-server] Loading model: {name} on {device}", flush=True)
        _model = whisper.load_model(name, device=device)
        print("[whisper-server] Model ready.", flush=True)
    return _model


@app.route("/", methods=["POST"])
@app.route("/v1/audio/transcriptions", methods=["POST"])
def transcribe():
    suffix = ".wav"
    if "file" in request.files:
        f = request.files["file"]
        suffix = os.path.splitext(f.filename or ".wav")[1] or ".wav"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            f.save(tmp.name)
            path = tmp.name
    elif request.data:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(request.data)
            path = tmp.name
    else:
        return jsonify({"error": "No audio provided"}), 400

    try:
        result = get_model().transcribe(path, language="ja")
        return jsonify({"text": result["text"]})
    finally:
        os.unlink(path)


if __name__ == "__main__":
    get_model()
    port = int(os.environ.get("PORT", 4444))
    print(f"[whisper-server] Listening on http://0.0.0.0:{port}", flush=True)
    app.run(host="0.0.0.0", port=port)
