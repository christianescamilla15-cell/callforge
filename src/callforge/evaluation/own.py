"""Measure the search on someone else's articles, before trusting an assistant with them.

    PYTHONPATH=src python -m callforge.evaluation.own articulos/ preguntas.csv --modelo bge-m3

`articulos/` holds .md or .txt files, one subject each. `preguntas.csv` has two columns: `pregunta`, as a
customer would ask it, and `articulo`, the file that answers it (several go separated by `|`; empty when
none does). It uses the production stores, and every model is also run with its vectors shuffled: a figure
that survives that is luck. Models run on this machine through Ollama, so nothing leaves it; without
`--modelo` only the keyword search is measured.
"""
from __future__ import annotations

import argparse
import csv
import io
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx

from callforge.evaluation.dataset import Document, EvalSet, Question, fold
from callforge.evaluation.embedding_cache import CachedEmbeddingProvider, ShuffledEmbeddingProvider
from callforge.evaluation.metrics import hit_at_k
from callforge.evaluation.rag import (
    DEPTH,
    MIN_SIMILARITY,
    TOP_K,
    OpenAICompatibleEmbeddings,
    build_store,
    compute_embeddings,
)
from callforge.infrastructure.knowledge.embeddings import EmbeddingProvider, OllamaEmbeddingProvider

LONG = 6_000  # letters; past the context of a small embedder, Ollama reads the beginning and says nothing
KEYWORDS, CONTROL = "sólo palabras", "control con los vectores revueltos"


class BadInput(ValueError):
    """The folder or the sheet can't be measured. The message goes to a person."""


@dataclass(frozen=True)
class Measure:
    name: str
    ranked: dict[str, list[str]]  # question id -> articles found, best first

    def right(self, eval_set: EvalSet) -> int:
        return sum(int(hit_at_k(self.ranked[q.id], q.sources, TOP_K)) for q in eval_set.questions)

    def silent(self, eval_set: EvalSet) -> int:
        return sum(not self.ranked[q.id] for q in eval_set.questions if not q.answerable)


def _read(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")  # what Excel and Notepad write in Spanish


def load_articles(folder: Path) -> tuple[Document, ...]:
    documents: dict[str, Document] = {}
    for path in sorted(p for p in folder.rglob("*") if p.suffix.lower() in (".md", ".txt") and p.is_file()):
        name = path.relative_to(folder).as_posix()
        lines = _read(path).strip().splitlines()
        title = path.stem.replace("-", " ").replace("_", " ")
        if lines and lines[0].startswith("# "):
            title, lines = lines[0][2:].strip(), lines[1:]
        content = "\n".join(lines).strip()
        if not content:
            raise BadInput(f"{name} está vacío")
        document = Document(id=name, title=title, content=content, tags=(), origin="propio")
        if document.fragment in documents:
            raise BadInput(f"{name} es igual a {documents[document.fragment].id}: deja sólo uno")
        documents[document.fragment] = document
    if len(documents) < 2:
        raise BadInput(f"hacen falta al menos dos artículos .md o .txt en {folder}")
    return tuple(documents.values())


def load_questions(sheet: Path, documents: Sequence[Document]) -> tuple[Question, ...]:
    text = _read(sheet)
    first = text.partition("\n")[0]
    separator = ";" if first.count(";") > first.count(",") else ","
    rows = csv.DictReader(io.StringIO(text, newline=""), delimiter=separator)
    rows.fieldnames = [fold(c or "") for c in rows.fieldnames or []]
    for column in ("pregunta", "articulo"):
        if column not in rows.fieldnames:
            raise BadInput(f"a {sheet.name} le falta la columna «{column}»")
    known = {d.id.lower(): d.id for d in documents}
    questions = []
    for number, row in enumerate(rows, start=1):
        asked, answers = (row["pregunta"] or "").strip(), (row["articulo"] or "").split("|")
        names = [a.strip() for a in answers if a.strip()]
        if not asked:
            raise BadInput(f"{sheet.name}, renglón {number}: no hay pregunta")
        if unknown := [n for n in names if n.lower() not in known]:
            raise BadInput(f"{sheet.name}, renglón {number}: no existe el artículo «{unknown[0]}»")
        questions.append(Question(id=str(number), kind="propia" if names else "fuera_de_dominio", text=asked,
                                  sources=tuple(known[n.lower()] for n in names), reference="", key_facts=()))
    if not any(q.answerable for q in questions):
        raise BadInput(f"{sheet.name} no trae ninguna pregunta con su artículo")
    return tuple(questions)


def measure(eval_set: EvalSet, name: str, embedder: EmbeddingProvider | None = None,
            floor: float = -1.0) -> Measure:
    store = build_store(eval_set, embedder, min_similarity=floor)
    return Measure(name, {q.id: [s.document_id for s in store.search(q.text, top_k=DEPTH)]
                          for q in eval_set.questions})


def measure_model(eval_set: EvalSet, embedder: EmbeddingProvider, model: str) -> list[Measure]:
    """As it ranks, with today's minimum similarity, and shuffled."""
    shuffled = ShuffledEmbeddingProvider(embedder, [d.fragment for d in eval_set.documents])
    return [measure(eval_set, model, embedder),
            measure(eval_set, f"{model}, similitud mínima {MIN_SIMILARITY}", embedder, MIN_SIMILARITY),
            measure(eval_set, f"{model}, {CONTROL}", shuffled)]


def embed_everything(eval_set: EvalSet, provider: EmbeddingProvider, model: str) -> CachedEmbeddingProvider:
    """All the vectors first: the store falls back to keywords when a model fails, and would hide it here."""
    with tempfile.TemporaryDirectory() as folder:
        path = compute_embeddings(provider, "propio", eval_set, model, Path(folder) / "vectores.json")
        return CachedEmbeddingProvider(path)


def report(eval_set: EvalSet, measures: Sequence[Measure]) -> str:
    asked = sum(q.answerable for q in eval_set.questions)
    others = len(eval_set.questions) - asked
    width = max(len(m.name) for m in measures)
    lines = [f"{len(eval_set.documents)} artículos · "
             f"{asked} preguntas con respuesta · {others} sin respuesta", "",
             f"{'':{width}}  artículo correcto entre los {TOP_K} primeros"
             + ("  ·  no trae nada cuando no hay respuesta" if others else "")]
    for m in measures:
        lines.append(f"{m.name:{width}}  {m.right(eval_set):>4} de {asked}"
                     + (f"  ·  {m.silent(eval_set)} de {others}" if others else ""))
    # The first one wins a tie: the simplest option is listed first.
    best = max((m for m in measures if CONTROL not in m.name), key=lambda m: m.right(eval_set))
    missed = [q for q in eval_set.questions
              if q.answerable and not hit_at_k(best.ranked[q.id], q.sources, TOP_K)]
    if missed:
        lines += ["", f"Lo que no encontró «{best.name}», la mejor:"]
        lines += [f"  {q.id}. {q.text}\n     esperaba {' o '.join(q.sources)}; "
                  f"trajo {', '.join(best.ranked[q.id][:TOP_K]) or 'nada'}" for q in missed[:10]]
        if len(missed) > 10:
            lines.append(f"  … y {len(missed) - 10} más (con --salida están todas)")
    if long := [d.id for d in eval_set.documents if len(d.fragment) > LONG]:
        lines += ["", f"Más de {LONG:,} letras: {', '.join(long[:5])}{' …' if len(long) > 5 else ''}. "
                      "Un modelo puede leer sólo el principio; conviene partirlos por tema."]
    if asked < 30:
        lines += ["", f"Con {asked} preguntas, una más o una menos mueve mucho la cuenta. Junta al menos 30."]
    return "\n".join(lines)


def _cell(text: str) -> str:
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def write_sheet(path: Path, eval_set: EvalSet, measures: Sequence[Measure]) -> None:
    """One row per question; each option says in which place the right article came up."""
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        sheet = csv.writer(file)
        sheet.writerow(["pregunta", "articulo", *(m.name for m in measures)])
        for q in eval_set.questions:
            places = []
            for m in measures:
                found = m.ranked[q.id]
                place = next((i for i, d in enumerate(found, start=1) if d in q.sources), None)
                places.append(place or (f"no salió entre {DEPTH}" if q.answerable else
                                        "nada" if not found else f"trajo {found[0]}"))
            sheet.writerow([_cell(q.text), _cell("|".join(q.sources)), *places])


def main(argv: Sequence[str] | None = None,
         provider: Callable[[str], EmbeddingProvider] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m callforge.evaluation.own",
        description="Mide si la búsqueda encuentra el artículo correcto entre los tuyos")
    parser.add_argument("articulos", type=Path, help="carpeta con archivos .md o .txt, uno por tema")
    parser.add_argument("preguntas", type=Path, help="CSV con las columnas pregunta y articulo")
    parser.add_argument("--modelo", action="append", default=[],
                        help="modelo de embeddings; se puede repetir")
    parser.add_argument("--url", default="http://localhost:11434")
    parser.add_argument("--api", choices=("ollama", "openai"), default="ollama")
    parser.add_argument("--salida", type=Path, help="CSV con el lugar en que salió cada artículo")
    args = parser.parse_args(argv)
    if provider is None:
        def provider(model: str) -> EmbeddingProvider:
            return (OllamaEmbeddingProvider(args.url, model, timeout=300.0) if args.api == "ollama"
                    else OpenAICompatibleEmbeddings(args.url, model, timeout=300.0))
    try:
        documents = load_articles(args.articulos)
        eval_set = EvalSet("propio", documents, load_questions(args.preguntas, documents))
        measures = [measure(eval_set, KEYWORDS)]
        for model in dict.fromkeys(args.modelo):
            measures += measure_model(eval_set, embed_everything(eval_set, provider(model), model), model)
    except (BadInput, OSError) as error:
        print(f"No se midió nada: {error}", file=sys.stderr)
        return 2
    except httpx.HTTPError as error:
        print(f"No se midió nada: el modelo «{model}» no respondió en {args.url} ({error})", file=sys.stderr)
        return 2
    print(report(eval_set, measures))
    if args.salida:
        write_sheet(args.salida, eval_set, measures)
        print(f"\nCada pregunta, en {args.salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
