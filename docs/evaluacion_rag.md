# Evaluación del RAG

Cómo se mide la recuperación de conocimiento de CallForge y la calidad de las respuestas que se apoyan en ella,
con qué cifras, y qué compuerta las cuida en el CI. El bloque de cifras de la sección 4 lo escribe
`python -m callforge.evaluation.rag --informe` y el CI exige que esté al día (`--revisar-informe`): ninguna cifra
de esa sección está escrita a mano.

## 1. Qué se evalúa

El turno de soporte busca en la base de conocimiento del tenant (`HybridKnowledgeStore`: embeddings
`bge-m3` con coseno y piso de similitud 0.40; si el embedder falla, palabras clave) y le pasa los 3
mejores fragmentos al `SupportAgent`, que debe responder SÓLO con ellos y, desde este cambio, devolver en
`citations` los números de los fragmentos que respaldan su respuesta. Se mide:

1. **Recuperación**, sin LLM: hit@1/3/5, MRR@10 y **cobertura de citas@3** (qué parte de las fuentes que una
   respuesta necesita quedó entre los 3 fragmentos que puede citar). Se compara el híbrido de producción con su
   caída a palabras clave, por tipo de pregunta.
2. **Respuestas**, con verificación determinista: **fidelidad** (cada afirmación —oración declarativa con al
   menos tres palabras de contenido— debe estar respaldada por los fragmentos que la respuesta CITA: ≥ 60 % de
   sus raíces y TODAS sus cifras aparecen ahí), citas válidas y fantasma, si cita la fuente esperada,
   **exactitud** contra la referencia (hechos clave presentes y F1 de tokens) y abstención (fuera de dominio
   debe abstenerse; con respuesta, no).
3. **Juez LLM opcional**: un modelo local dice, afirmación por afirmación, si los fragmentos que vio el agente
   la respaldan; se reporta su acuerdo con el verificador determinista, que es más estricto porque además exige
   que la respuesta cite el fragmento correcto. Nunca entra a la compuerta.

## 2. El conjunto de evaluación (`evaluacion/rag/`)

- `corpus.json`: 40 documentos de una base de soporte de un proveedor de internet, telefonía y TV en casa.
  La base del repo sólo traía dos documentos de ejemplo (`scripts/e2e_probe.py`: reiniciar el módem y política
  de facturación), que entran tal cual (`origen: repo`). Los otros 38 son **sintéticos**, coherentes con ese
  dominio (módem y luces, wifi, velocidad, fallas masivas, visitas técnicas, planes, pagos, recargos y
  reconexión, aclaraciones, reembolsos de saldo, facturación electrónica, cancelación y equipos, cuenta y
  seguridad, quejas, compensaciones…), con cifras concretas y **distractores** deliberados (pago domiciliado /
  en tienda / en línea; costo de la visita / cancelarla; wifi lento / prueba de velocidad / cambio de plan).
- `preguntas.json`: 86 preguntas, cada una con sus fuentes esperadas, una respuesta de referencia y sus hechos
  clave (frases que aparecen TEXTUALMENTE en la fuente): 32 **literales** (usan las palabras del artículo), 32
  **paráfrasis** (lo mismo con otras palabras: «el aparatito del wifi»; casi sin palabras de contenido en común
  con su fuente: el traslape medido está en la sección 4), 14 **multi** (necesitan dos documentos) y 8 **fuera
  de dominio** (la base no tiene la respuesta: lo correcto es abstenerse).
- `embeddings/bge-m3.json`: los vectores reales de cada fragmento y cada pregunta (float16, llave
  `sha256(modelo + texto)`), para que el CI mida el híbrido sin red. Un texto editado o de otro modelo es un
  fallo de caché, y como el híbrido degradaría EN SILENCIO a palabras clave, la corrida los cuenta y la
  compuerta rechaza cualquier fallo.
- `compuerta.json`: umbrales y relaciones de la compuerta. `respuestas/`: instantánea versionada de las
  respuestas de un LLM local (sección 5).

`tests/test_evaluacion_rag.py` valida el conjunto (fuentes que existen, hechos textuales en su fuente, todo
documento usado como fuente) y demuestra que el validador detecta uno roto.

### De dónde salen los vectores

En esta máquina no hay Ollama, así que los vectores se calcularon con `llama-cpp-python` en proceso
(`scripts/evaluar_rag_local.py embeddings`) y los mismos modelos que sirve Ollama. La equivalencia se comprobó
con `nomic-embed-text` (nomic-embed-text-v1.5, pesos f16 en GGUF): los cuatro pares del sondeo en vivo
contra Ollama que calibró el piso en junio (`scripts/probe_embeddings.py`, «relevantes ~0.7+, no relacionados
~0.45–0.52») dan aquí 0.732 (internet ↔ módem), 0.500, 0.509 y 0.460. Con Ollama disponible, el mismo caché se
regenera contra el servidor real: `python -m callforge.evaluation.rag embeddings --url http://localhost:11434
--motor "ollama <versión>"`.

## 3. Cómo se corre

```bash
PYTHONPATH=src python -m callforge.evaluation.rag                       # mide e imprime todo
PYTHONPATH=src python -m callforge.evaluation.rag --compuerta           # sale con 1 bajo los umbrales (CI)
PYTHONPATH=src python -m callforge.evaluation.rag --sabotaje embeddings_barajados --compuerta   # debe salir 1
PYTHONPATH=src python -m callforge.evaluation.rag --informe             # reescribe la sección 4
# con un modelo (manual, nunca en el CI)
PYTHONPATH=src python scripts/evaluar_rag_local.py llm --gguf <modelo.gguf> --modelo <nombre> --juez
```

Top-k (3) y piso (0.40) se leen de los valores por omisión de `Settings`: la evaluación mide la configuración
de producción, no una copia.

## 4. Resultados

<!-- metricas:inicio -->

Conjunto `2026-11-25/2026-11-25`: 40 documentos, 86 preguntas (32 literales, 32 paráfrasis, 14 multi, 8 fuera de dominio); raíces de contenido que comparte una pregunta con su fuente, en promedio: literales 4.72, paráfrasis 0.34, multi 5.5. top-k = 3, piso de similitud = 0.4, embeddings `bge-m3` (llama-cpp-python 0.3.38 (CPU, en proceso) · bge-m3-FP16.gguf).

**Recuperación** (preguntas con respuesta; la abstención es sobre las de fuera de dominio)

| Recuperador | hit@1 | hit@3 | hit@5 | MRR@10 | cobertura de citas@3 | sin resultados | hit@3 literal | hit@3 paráfrasis | hit@3 multi | abstención fuera de dominio |
|---|---|---|---|---|---|---|---|---|---|---|
| Palabras clave (caída) | 51.3 % | 56.4 % | 59.0 % | 0.542 | 55.1 % | 2.6 % | 100.0 % | 0.0 % | 85.7 % | 0.0 % |
| Híbrido (embeddings, piso 0.4) | 79.5 % | 93.6 % | 98.7 % | 0.872 | 92.3 % | 0.0 % | 100.0 % | 84.4 % | 100.0 % | 25.0 % |
| Embeddings sin piso (referencia) | 79.5 % | 93.6 % | 98.7 % | 0.872 | 92.3 % | 0.0 % | 100.0 % | 84.4 % | 100.0 % | 0.0 % |
| Fusión RRF palabras + embeddings (referencia) | 60.3 % | 62.8 % | 68.0 % | 0.634 | 61.5 % | 0.0 % | 100.0 % | 9.4 % | 100.0 % | 0.0 % |
| Otro modelo, `nomic-embed-text`, sin piso (referencia) | 59.0 % | 64.1 % | 69.2 % | 0.636 | 62.8 % | 0.0 % | 100.0 % | 15.6 % | 92.9 % | 0.0 % |
| Otro modelo, `nomic-embed-text`, piso 0.4 (referencia) | 59.0 % | 64.1 % | 69.2 % | 0.636 | 62.8 % | 0.0 % | 100.0 % | 15.6 % | 92.9 % | 0.0 % |
| Control: embeddings barajados | 3.9 % | 3.9 % | 10.3 % | 0.082 | 3.2 % | 0.0 % | 0.0 % | 6.2 % | 7.1 % | 25.0 % |
| Control: recuperador al azar | 1.3 % | 10.3 % | 14.1 % | 0.072 | 8.3 % | 0.0 % | 6.2 % | 9.4 % | 21.4 % | 0.0 % |

**¿Dónde podría cortar un piso de similitud?** (mejor coseno de cada pregunta, sin piso)

| Embeddings | mínimo con respuesta | mediana con respuesta | máximo fuera de dominio |
|---|---|---|---|
| `bge-m3` | 0.439 | 0.673 | 0.629 |
| `nomic-embed-text` | 0.561 | 0.734 | 0.718 |

**Respuestas** (fidelidad y citas verificadas sin LLM contra los fragmentos citados)

| Generador | fidelidad | respuestas 100 % fieles | con cita válida | cita la fuente esperada | hechos clave | F1 vs. referencia | abstención fuera de dominio | abstención indebida | citas fantasma | afirmaciones con cifra sin respaldo |
|---|---|---|---|---|---|---|---|---|---|---|
| Extractivo sobre el híbrido | 100.0 % | 100.0 % | 100.0 % | 74.4 % | 55.1 % | 36.2 % | 25.0 % | 0.0 % | 0 | 0 de 162 |
| Extractivo sobre palabras clave | 100.0 % | 100.0 % | 100.0 % | 56.4 % | 42.3 % | 28.6 % | 0.0 % | 2.6 % | 0 | 0 de 159 |
| LLM `qwen2.5-1.5b-instruct-q4_k_m` sobre lo que encontró `nomic-embed-text` | 61.1 % | 51.9 % | 96.2 % | 55.1 % | 48.1 % | 39.9 % | 37.5 % | 0.0 % | 0 | 13 de 198 |
| Control: cifras alteradas (extractivo) | 38.5 % | 12.8 % | 100.0 % | 74.4 % | 11.5 % | 31.1 % | 25.0 % | 0.0 % | 0 | 101 de 162 |

**Juez LLM (opcional, no entra a la compuerta)**

| Respuestas | fidelidad según el juez | acuerdo con el verificador determinista | afirmaciones comparadas | sólo el juez la respalda | sólo el verificador la respalda | respuestas que el juez no pudo calificar |
|---|---|---|---|---|---|---|
| `llm_qwen2.5-1.5b-instruct-q4-k-m` | 67.1 % | 78.9 % | 185 | 33 | 6 | 13 |

**Compuerta** (`evaluacion/rag/compuerta.json`)

| Corrida | Resultado |
|---|---|
| Medición real | pasa |
| Control: embeddings barajados | FALLA (10 umbrales) |
| Control: recuperador al azar | FALLA (12 umbrales) |
| Control: cifras alteradas | FALLA (4 umbrales) |

<!-- metricas:fin -->

## 5. Hallazgos

1. **Con otras palabras, el modelo anterior no encontraba casi nada.** Con las palabras del artículo, los dos
   recuperadores aciertan el 100 % en el top-3. Con otras palabras, la búsqueda por palabras clave cae a 0 %
   (no hay qué empatar) y `nomic-embed-text`, el modelo en uso hasta el 26-dic-2026, sólo subía a 15.6 % (5 de
   32): lo mismo que el azar (9.4 % el recuperador aleatorio). Se entrenó casi sólo en inglés.
2. **`bge-m3` sí las encuentra, y es el modelo en uso.** Con el mismo conjunto llega a 84.4 % en paráfrasis (27
   de 32) y a 93.6 % en hit@3 (73 de 78 contra 50 de 78), con MRR de 0.872. Con los vectores barajados cae
   como debe. La fusión RRF de palabras clave y vectores no mejora: el ruido léxico empuja hacia abajo los
   aciertos por significado.
3. **El piso es 0.40 y no hace milagros.** La escala de similitud cambia con el modelo, así que el 0.55 anterior
   no servía: con bge-m3 dejaba sin nada al 19.2 % de las preguntas que sí tienen respuesta. Entre 0.40 y 0.42
   no se pierde ningún acierto y se callan 2 de las 8 preguntas fuera de dominio; se eligió 0.40 por dejar
   margen con el acierto más bajo (0.434). A partir de 0.44 cada pregunta ajena que se calla cuesta al menos un
   acierto. Tampoco aquí hay un umbral que separe del todo: quien decide que no hay respuesta es el agente, no
   el piso. Se ajustó sobre este mismo conjunto, que sólo trae 8 preguntas ajenas: con los artículos de una
   empresa se mide otra vez (`python -m callforge.evaluation.own`).
4. **Cambiar de modelo no era sólo una variable.** Los vectores de dos modelos no se comparan, y la base no
   guardaba cuál hizo cada uno. Ahora lo guarda (migración 0007): un vector de otro modelo se calcula de nuevo
   antes de compararlo, y `python -m callforge.reembed` recalcula de una vez la base de cada empresa.
5. **Un LLM chico, medido con el prompt de producción.** La instantánea `respuestas/qwen2.5-1.5b-instruct-q4-k-m.json`
   es el `SupportAgent` real (mismo prompt y contrato JSON) sobre lo que encontraba `nomic-embed-text`, con
   Qwen2.5-1.5B-Instruct Q4_K_M en llama.cpp, temperatura 0 y semilla fija; el juez es el mismo modelo. Cita
   algo válido en el 96.2 % de las respuestas y nunca un fragmento inexistente, pero sólo el 61.1 % de sus
   afirmaciones están respaldadas por lo que cita (51.9 % de respuestas totalmente fieles), y 13 de sus 198
   afirmaciones traen una cifra que no está en sus citas: en P081, fuera de dominio, inventó un rango de
   precios de celulares («$100 a $500») y citó dos fragmentos que no hablan de eso; en P005 dio la regla de
   la contraseña del wifi con la cifra correcta pero citando el fragmento equivocado. Trae los hechos clave
   igual que el extractivo con ese mismo buscador (48.1 %) con mejor F1 contra la referencia (39.9 % contra 31.8 %), se abstiene
   bien en 3 de 8 fuera de dominio y nunca se abstiene cuando sí hay respuesta. Dos de sus negativas («no puedo
   ayudarte con eso», «no tengo información sobre el resultado del partido») citan fragmentos de todos modos;
   la métrica no las cuenta como abstención (abstenerse es no citar nada).
6. **Juez y verificador coinciden en el 78.9 % de 185 afirmaciones.** Cuando difieren, casi siempre es el
   juez el que respalda y el verificador el que no (33 contra 6): el juez ve los tres fragmentos mostrados y
   acepta una afirmación aunque la respuesta haya citado otro, o la acepta parafraseada; el verificador exige
   la cita correcta y las cifras textuales. En las 6 contrarias está el límite léxico del verificador: «No, no
   cobramos por cancelar el servicio» comparte las palabras de su fuente y la contradice. El juez de 1.5B no
   pudo calificar 13 respuestas (salida fuera de contrato), por eso no bloquea nada.
7. **El extractivo es la línea base, no la meta.** Copia oraciones de los fragmentos, así que su fidelidad es
   100 % por construcción; lo que mide es el camino recuperación → respuesta: con `bge-m3` cita la fuente
   esperada en 74.4 % (antes 60.3 %) y trae los hechos clave en 55.1 % (antes 48.1 %). Lo que falta hasta el
   93.6 % de hit@3 se pierde al elegir las oraciones.
8. **Los controles negativos funcionan.** Con los vectores barajados el híbrido cae a 3.9 % en hit@3 y la
   compuerta falla en 10 umbrales; con un recuperador al azar, en 12; con las cifras de las respuestas movidas
   en uno (60 → 61), la fidelidad del extractivo baja de 100 % a 38.5 %, la del LLM de 61.1 % a 18.7 %, y la
   compuerta falla en 4 umbrales.

## 6. Compuerta del CI

`evaluacion/rag/compuerta.json` fija, sobre métricas deterministas: hit@3, MRR@10, cobertura de citas@3 y hit@3
literal de los dos recuperadores; además hit@3 de paráfrasis y multi del híbrido; y fidelidad, citas válidas,
cita de la fuente esperada y hechos clave del extractivo sobre el híbrido y de la instantánea del LLM (sobre
una instantánea fija, el verificador es determinista). Cada umbral está a unos 0.02 de lo
medido (una prueba exige que ninguno quede más de 0.10 abajo, para que no sean de adorno). Dos relaciones
exigen que el híbrido no sea peor que su caída a palabras clave en hit@3 y MRR. La compuerta también rechaza
la corrida si el híbrido tuvo un solo fallo de caché.

El job `pruebas` del CI corre la compuerta, corre el control negativo (`--sabotaje embeddings_barajados
--compuerta` DEBE salir con 1) y revisa que este informe esté al día. `tests/test_evaluacion_rag.py` repite
los tres sabotajes y verifica que cada uno tumbe el umbral que le corresponde.

Los umbrales se suben cuando la medición sube (p. ej. al adoptar otro embedder); bajarlos exige explicarlo en
este informe.

## 7. Límites de esta evaluación

- El corpus es sintético salvo dos documentos, redactado con ayuda de un asistente de IA y validado por
  script (fuentes, hechos textuales, cobertura, traslape). Mide la recuperación en este dominio y en español;
  no es una muestra de conversaciones reales.
- Cada documento es un fragmento (de 33 a 111 palabras): no se evalúa la partición en fragmentos.
- Con 32 preguntas por tipo, cada pregunta mueve 3.1 puntos; las diferencias pequeñas entre configuraciones no
  son significativas. Las grandes (15.6 % contra 84.4 % en paráfrasis) sí.
- La instantánea del LLM se hizo con lo que encontraba el modelo anterior. Mide si el agente es fiel a los
  fragmentos que ve, no cuánto mejoran sus respuestas con el buscador nuevo: eso falta repetirlo.
- Los hechos clave se comparan textualmente: una respuesta correcta que dice «un minuto» en vez de «60
  segundos» cuenta como faltante. El F1 contra la referencia compensa en parte.
- El verificador de fidelidad es léxico: una afirmación que niega su fuente con las mismas palabras («no se
  cobra» contra «se cobra») puede pasar. Las cifras sí se exigen exactas. Para lo demás está el juez.
- Los vectores se calcularon con llama.cpp en proceso, no con el servidor de Ollama; la equivalencia se
  comprobó con los pares del sondeo de junio (sección 2).
- El LLM medido es chico (1.5B, cuantizado) para no competir por memoria con otros procesos de la máquina; es
  una línea base de lo que el prompt logra con un modelo local barato, no lo que daría el modelo de
  producción en la nube. El juez es ese mismo modelo: sus cifras son orientativas. Regenerar la instantánea
  con otro modelo es un comando (sección 3) y la compuerta dirá si mejora.
