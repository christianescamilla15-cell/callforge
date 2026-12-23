"""Una excepción de seguridad es una afirmación: aquí se comprueba.

`.pip-audit-ignore` exceptúa cuatro avisos de orjson porque Switchboard no lo llama. Si un cambio (un rastreo
encendido, el cliente remoto de LangGraph, una versión nueva) empezara a usarlo, estas pruebas lo dicen.
"""
from __future__ import annotations

import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import orjson
import pytest

from tests.test_paridad_motores import ESCENARIOS, _correr_escenario

RAIZ = Path(__file__).resolve().parents[1]


def _minar_orjson(monkeypatch) -> list[str]:
    """Sustituye dumps y loads en TODOS los módulos ya cargados que guardaron una referencia."""
    llamadas: list[str] = []
    for nombre in ("dumps", "loads"):
        original = getattr(orjson, nombre)

        def mina(*args, _nombre=nombre, _original=original, **kwargs):
            llamadas.append(_nombre)
            return _original(*args, **kwargs)

        for modulo in list(sys.modules.values()):
            for atributo, valor in list(getattr(modulo, "__dict__", {}).items()):
                if valor is original:
                    monkeypatch.setattr(modulo, atributo, mina)
    return llamadas


def test_el_motor_de_langgraph_no_llama_a_orjson(monkeypatch):
    llamadas = _minar_orjson(monkeypatch)
    for escenario in ESCENARIOS:
        _correr_escenario(escenario, "langgraph")
    assert llamadas == []


def test_la_mina_se_nota_si_alguien_llama(monkeypatch):
    """Control negativo: LangSmith guardó su propia referencia a dumps, y también queda minada."""
    from langsmith._internal import _orjson

    llamadas = _minar_orjson(monkeypatch)
    orjson.loads(orjson.dumps({"a": 1}))
    _orjson.dumps({"b": 2})
    assert llamadas == ["dumps", "loads", "dumps"]


def _excepciones(ruta: Path) -> subprocess.CompletedProcess[str]:
    orden = [sys.executable, str(RAIZ / "herramientas" / "verificar_reportes.py"), "excepciones", str(ruta)]
    return subprocess.run(orden, capture_output=True, text=True, check=False)


def test_una_excepcion_vigente_llega_a_pip_audit(tmp_path):
    archivo = tmp_path / "excepciones"
    archivo.write_text(f"# comentario\n\nPYSEC-2026-1 exp:{date.today()}  # motivo: sin arreglo\n",
                       encoding="utf-8")
    corrida = _excepciones(archivo)
    assert (corrida.returncode, corrida.stdout.strip()) == (0, "--ignore-vuln PYSEC-2026-1")


@pytest.mark.parametrize("linea", [
    f"PYSEC-2026-1 exp:{date.today() - timedelta(days=1)}  # motivo: sin arreglo",
    "PYSEC-2026-1 exp:2999-01-01",
    "PYSEC-2026-1  # motivo: sin fecha",
], ids=["vencida", "sin_motivo", "sin_fecha"])
def test_una_excepcion_vencida_o_incompleta_bloquea(tmp_path, linea):
    archivo = tmp_path / "excepciones"
    archivo.write_text(linea + "\n", encoding="utf-8")
    corrida = _excepciones(archivo)
    assert corrida.returncode == 1
    assert corrida.stdout == ""
    assert "excepciones:1" in corrida.stderr
