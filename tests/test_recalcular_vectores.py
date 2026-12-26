"""Recalcular los vectores al cambiar de modelo: todas las empresas, sin perder lo hecho si se corta."""
from __future__ import annotations

import httpx
import pytest

from callforge.application.unit_of_work import UnitOfWork
from callforge.domain.entities import KnowledgeDocument
from callforge.infrastructure.database import build_engine, build_session_factory, run_migrations
from callforge.infrastructure.knowledge.embeddings import EmbeddingProvider
from callforge.infrastructure.knowledge.store import BATCH
from callforge.reembed import main

POR_EMPRESA = {"a": BATCH + 3, "b": 2}


class Modelo(EmbeddingProvider):
    model = "nuevo"

    def __init__(self, falla_en: int | None = None) -> None:
        self.llamadas, self._falla_en = 0, falla_en

    def embed(self, texts):
        self.llamadas += 1
        if self.llamadas == self._falla_en:
            raise httpx.ConnectError("conexión rechazada")
        return [[1.0, 0.5] for _ in texts]


@pytest.fixture
def modelos(settings):
    """Dos empresas con vectores del modelo anterior; devuelve cómo ver cuál tiene cada documento."""
    engine = build_engine(settings.database_url)
    run_migrations(engine)
    sesiones = build_session_factory(engine)
    for empresa, cuantos in POR_EMPRESA.items():
        with sesiones() as sesion:
            uow = UnitOfWork(sesion, tenant_id=empresa)
            for i in range(cuantos):
                uow.knowledge.add(KnowledgeDocument(title=f"{empresa}{i}", content="texto",
                                                    embedding=[0.1], embedding_model="viejo"))
            uow.commit()

    def leer(empresa: str) -> list[str | None]:
        with sesiones() as sesion:
            return [d.embedding_model for d in UnitOfWork(sesion, tenant_id=empresa).knowledge.list_all()]
    return leer


def test_recalcula_todas_las_empresas_y_la_segunda_vez_no_hace_nada(settings, modelos, capsys):
    assert main(settings, Modelo()) == 0
    assert {e: modelos(e) for e in POR_EMPRESA} == {e: ["nuevo"] * n for e, n in POR_EMPRESA.items()}
    otra_vez = Modelo()
    assert main(settings, otra_vez) == 0
    assert otra_vez.llamadas == 0
    assert "a: 0 de 19 documentos" in capsys.readouterr().out


def test_si_el_modelo_se_cae_dice_que_falta_y_conserva_lo_hecho(settings, modelos, capsys):
    assert main(settings, Modelo(falla_en=2)) == 1
    assert "a: faltan 3 de 19. «nuevo» no respondió" in capsys.readouterr().err
    assert modelos("a").count("nuevo") == BATCH
    assert main(settings, Modelo()) == 0
    assert set(modelos("a") + modelos("b")) == {"nuevo"}
