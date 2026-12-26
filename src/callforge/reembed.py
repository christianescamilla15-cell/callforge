"""Compute again the knowledge vectors made by another embedding model, for every company.

    python -m callforge.reembed

Run it after changing `EMBEDDING_MODEL`. Until a company's documents are all done, its searches go by
keywords. It saves after each batch, so it can be stopped and started again.
"""
from __future__ import annotations

import sys

import httpx
from sqlalchemy import select

from callforge.application.unit_of_work import UnitOfWork
from callforge.config import Settings, get_settings
from callforge.infrastructure.database import build_engine, build_session_factory, run_migrations
from callforge.infrastructure.knowledge.embeddings import EmbeddingProvider, OllamaEmbeddingProvider
from callforge.infrastructure.knowledge.store import HybridKnowledgeStore
from callforge.infrastructure.models import KnowledgeDocumentModel


def main(settings: Settings | None = None, embedder: EmbeddingProvider | None = None) -> int:
    settings = settings or get_settings()
    embedder = embedder or OllamaEmbeddingProvider(settings.ollama_base_url, settings.embedding_model, 300.0)
    engine = build_engine(settings.database_url)
    run_migrations(engine)
    with build_session_factory(engine)() as session:
        tenants = session.scalars(select(KnowledgeDocumentModel.tenant_id).distinct()).all()
        for tenant in sorted(tenants):
            uow = UnitOfWork(session, tenant_id=tenant)
            documents = uow.knowledge.list_all()
            pending = sum(not d.embedding or d.embedding_model != embedder.model for d in documents)
            store, left = HybridKnowledgeStore(uow.knowledge, embedder), pending
            while left:
                try:
                    left = store.embed_pending(documents)
                except httpx.HTTPError as error:
                    print(f"{tenant}: faltan {left} de {len(documents)}. «{embedder.model}» no respondió "
                          f"({error}). ¿Está descargado? ollama pull {embedder.model}", file=sys.stderr)
                    return 1
                uow.commit()
            print(f"{tenant}: {pending} de {len(documents)} documentos calculados con {embedder.model}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
