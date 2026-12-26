"""Medir la búsqueda con artículos ajenos.

La prueba principal escribe el conjunto versionado como lo entregaría un cliente (una carpeta y una hoja) y
exige las mismas cifras que ya publica el informe, con los vectores reales guardados de los dos modelos.
"""
from __future__ import annotations

import csv
from pathlib import Path

import httpx
import pytest

from callforge.evaluation import own, rag
from callforge.evaluation.dataset import load_eval_set
from callforge.evaluation.embedding_cache import CachedEmbeddingProvider

GUARDADOS = {"bge-m3": rag.EMBEDDINGS, "nomic-embed-text": rag.CANDIDATES / "nomic-embed-text.json"}


def guardado(modelo: str) -> CachedEmbeddingProvider:
    return CachedEmbeddingProvider(GUARDADOS[modelo])


@pytest.fixture
def entrega(tmp_path):
    """Escribe la carpeta y la hoja, y devuelve los argumentos del comando."""
    def escribe(articulos: dict[str, str], hoja: str) -> list[str]:
        for nombre, texto in articulos.items():
            ruta = tmp_path / "articulos" / nombre
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_text(texto, encoding="utf-8")
        (tmp_path / "preguntas.csv").write_text(hoja, encoding="utf-8")
        return [str(tmp_path / "articulos"), str(tmp_path / "preguntas.csv")]
    return escribe


DOS = {"envios.md": "# Envíos\nEl pedido llega en tres días.",
       "pagos/cobro-doble.txt": "Se devuelve en cinco días."}


def test_con_el_conjunto_versionado_da_las_cifras_del_informe(tmp_path, capsys):
    conjunto = load_eval_set()
    carpeta, hoja, salida = tmp_path / "a", tmp_path / "p.csv", tmp_path / "r.csv"
    carpeta.mkdir()
    for d in conjunto.documents:
        (carpeta / f"{d.id}.md").write_text(f"# {d.title}\n{d.content}\n", encoding="utf-8")
    with hoja.open("w", encoding="utf-8", newline="") as archivo:
        csv.writer(archivo).writerows([["Pregunta", "Artículo"], *(
            [q.text, " | ".join(f"{s}.md" for s in q.sources)] for q in conjunto.questions)])
    assert own.main([str(carpeta), str(hoja), "--modelo", "nomic-embed-text", "--modelo", "bge-m3",
                     "--salida", str(salida)], provider=guardado) == 0

    con_respuesta = sum(q.answerable for q in conjunto.questions)
    impreso = capsys.readouterr().out.splitlines()

    def aciertos(nombre: str) -> int:
        [renglon] = [r for r in impreso if r.startswith(f"{nombre}  ")]
        return int(renglon.removeprefix(nombre).split(f" de {con_respuesta}")[0])

    for modelo in GUARDADOS:
        con_minimo = f"{modelo}, similitud mínima {rag.MIN_SIMILARITY}"
        for nombre, minimo in ((modelo, -1.0), (con_minimo, rag.MIN_SIMILARITY)):
            informe = rag.evaluate_retrieval(rag.build_store(conjunto, guardado(modelo), minimo), conjunto)
            assert aciertos(nombre) == round(informe["resumen"][f"hit@{rag.TOP_K}"] * con_respuesta)
            if nombre == "bge-m3":
                fallos_del_informe = set(informe["fallos_top_k"])
        assert aciertos(f"{modelo}, {own.CONTROL}") < 0.3 * con_respuesta

    with salida.open(encoding="utf-8-sig", newline="") as archivo:
        renglones = list(csv.DictReader(archivo))
    fallos = {q.id for q, r in zip(conjunto.questions, renglones, strict=True)
              if q.answerable and not (r["bge-m3"].isdigit() and int(r["bge-m3"]) <= rag.TOP_K)}
    assert fallos == fallos_del_informe


def test_sin_modelo_mide_palabras_y_dice_que_no_encontro(entrega, capsys):
    hoja = ("pregunta;articulo\n\"¿Cuándo llega\nmi pedido?\";envios.md\n"
            "Me cobraron dos veces;PAGOS/cobro-doble.txt\n¿Venden bicicletas?;\n")
    assert own.main(entrega(DOS, hoja)) == 0
    impreso = capsys.readouterr().out
    assert "2 artículos · 2 preguntas con respuesta · 1 sin respuesta" in impreso
    assert "1 de 2  ·  1 de 1" in impreso
    assert "2. Me cobraron dos veces\n     esperaba pagos/cobro-doble.txt; trajo nada" in impreso
    assert "Junta al menos 30" in impreso


def test_avisa_de_un_articulo_que_el_modelo_puede_leer_a_medias(entrega, capsys):
    articulos = DOS | {"manual.md": "Todo junto. " * 600}
    assert own.main(entrega(articulos, "pregunta,articulo\n¿Mi pedido?,envios.md\n")) == 0
    assert "Más de 6,000 letras: manual.md." in capsys.readouterr().out


def test_un_modelo_que_no_responde_no_se_reporta_como_medido(entrega, capsys):
    """El buscador, si el modelo falla, usa palabras sin decirlo. Aquí eso sería una cifra falsa."""
    def caido(modelo: str):
        def embed(textos):
            raise httpx.ConnectError("conexión rechazada")
        proveedor = guardado("bge-m3")
        proveedor.embed = embed
        return proveedor
    argumentos = entrega(DOS, "pregunta,articulo\n¿Mi pedido?,envios.md\n")
    assert own.main([*argumentos, "--modelo", "bge-m3"], provider=caido) == 2
    salio = capsys.readouterr()
    assert salio.out == "" and "«bge-m3» no respondió" in salio.err


@pytest.mark.parametrize(("articulos", "hoja", "error"), [
    ({"a.md": "uno"}, "pregunta,articulo\nx,a.md\n", "al menos dos artículos"),
    ({"a.md": "uno", "b.md": "# Sólo título"}, "pregunta,articulo\nx,a.md\n", "b.md está vacío"),
    ({"a.md": "# T\nuno", "b.md": "# T\nuno"}, "pregunta,articulo\nx,a.md\n", "b.md es igual a a.md"),
    (DOS, "pregunta\nx\n", "falta la columna «articulo»"),
    (DOS, "pregunta,articulo\nx,envios.md\ny,envio.md\n", "renglón 2: no existe el artículo «envio.md»"),
    (DOS, "pregunta,articulo\n,envios.md\n", "renglón 1: no hay pregunta"),
    (DOS, "pregunta,articulo\nx,\n", "ninguna pregunta con su artículo"),
])
def test_lo_que_no_se_puede_medir_dice_por_que(entrega, capsys, articulos, hoja, error):
    assert own.main(entrega(articulos, hoja)) == 2
    assert error in capsys.readouterr().err


def test_una_pregunta_no_se_vuelve_formula_en_excel(entrega, tmp_path):
    salida: Path = tmp_path / "r.csv"
    argumentos = entrega(DOS, "pregunta,articulo\n=1+1 pedido,envios.md\n")
    assert own.main([*argumentos, "--salida", str(salida)]) == 0
    assert salida.read_text(encoding="utf-8-sig").splitlines()[1] == "'=1+1 pedido,envios.md,1"
