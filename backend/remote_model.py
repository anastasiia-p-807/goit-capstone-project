import httpx


class RemoteModel:
    def __init__(self, url: str):
        self.url = url.rstrip("/")

    def info(self) -> dict:
        try:
            response = httpx.get(f"{self.url}/health", timeout=1, trust_env=False)
            response.raise_for_status()
            data = response.json()
            return {key: data[key] for key in ("model_ready", "model_version", "model_kind")}
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return {"model_ready": False, "model_version": None, "model_kind": None}

    def predict(self, text: str) -> dict:
        try:
            response = httpx.post(f"{self.url}/predict", json={"text": text},
                                  timeout=httpx.Timeout(15, connect=1, read=30 + len(text) / 40),
                                  trust_env=False)
            response.raise_for_status()
            data = response.json()
            if isinstance(data, dict) and isinstance(data.get("markers"), list) and data.get("status") in (
                "complete", "uncertain", "unavailable"
            ):
                return data
        except (httpx.HTTPError, ValueError):
            pass
        return {"status": "unavailable", "markers": [], "emotions": [], "model_version": None}
