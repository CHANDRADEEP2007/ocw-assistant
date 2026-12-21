"""Regression tests for constructing the actual mounted Gradio application."""
from fastapi.testclient import TestClient


def test_app_starts_without_contacting_backend(monkeypatch):
    from ui import gradio_app

    def unexpected_model_request(*args, **kwargs):
        raise AssertionError("app construction must not contact its own server")

    monkeypatch.setattr(gradio_app, "_fetch_models", unexpected_model_request)
    from app import create_app

    application = create_app()
    with TestClient(application) as client:
        assert client.get("/openapi.json").status_code == 200
        response = client.get("/")
        assert response.status_code == 200
        assert "OCW Workspace" in response.text


def test_mounted_api_upload_stream_and_session_isolation(monkeypatch):
    from api import routes
    from app import app

    monkeypatch.setenv("OCW_API_TOKEN", "test-only-token")
    headers = {"Authorization": "Bearer test-only-token"}

    async def fake_stream(payload):
        assert "unique sample evidence" in payload["messages"][0]["content"]
        yield {"api_style": "openai", "data": {
            "choices": [{"delta": {"content": "verified"}, "finish_reason": None}],
        }}
        yield {"done": True}

    monkeypatch.setattr(routes.client, "stream_chat_completion", fake_stream)
    with TestClient(app) as client:
        assert client.get("/sessions/smoke/files").status_code == 401
        upload = client.post(
            "/api/upload", headers=headers,
            data={"session_id": "smoke"},
            files={"file": ("sample.txt", b"unique sample evidence", "text/plain")},
        )
        assert upload.status_code == 200
        file_id = upload.json()["file_id"]
        assert client.get("/sessions/smoke-other/files", headers=headers).json()["files"] == []
        response = client.post(
            "/v1/chat/completions", headers=headers,
            json={"model": "test-model", "stream": True,
                  "messages": [{"role": "user", "content": "sample evidence"}],
                  "session_id": "smoke", "file_ids": [file_id]},
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert "verified" in response.text
        assert "data: [DONE]" in response.text
        assert client.delete(f"/sessions/smoke/files/{file_id}", headers=headers).status_code == 200
