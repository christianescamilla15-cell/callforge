from __future__ import annotations

from abc import ABC, abstractmethod

import httpx


class EmbeddingProvider(ABC):
    name: str = "base"
    model: str = ""  # stored next to each vector, so a change of model is noticed

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class OllamaEmbeddingProvider(EmbeddingProvider):
    """Local embeddings via Ollama's /api/embed (e.g. bge-m3). Zero cost."""

    name = "ollama"

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = "bge-m3",
        timeout: float = 30.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self.model = model
        self._timeout = timeout

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        response = httpx.post(
            f"{self._base_url}/api/embed",
            json={"model": self.model, "input": texts},
            timeout=self._timeout,
        )
        response.raise_for_status()
        return response.json()["embeddings"]
