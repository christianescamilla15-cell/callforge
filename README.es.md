# Switchboard · `callforge`

[![ci](https://github.com/christianescamilla15-cell/callforge/actions/workflows/ci.yml/badge.svg)](https://github.com/christianescamilla15-cell/callforge/actions/workflows/ci.yml)
[![seguridad](https://github.com/christianescamilla15-cell/callforge/actions/workflows/seguridad.yml/badge.svg)](https://github.com/christianescamilla15-cell/callforge/actions/workflows/seguridad.yml)

[English](README.md) · **Español**

**Medir la búsqueda antes de confiar en la respuesta.**

Switchboard es un asistente de soporte: recibe una pregunta por voz o por texto, la busca en los artículos de una empresa y
contesta. Seis agentes se reparten el trabajo: uno clasifica la pregunta, dos contestan, uno califica la respuesta, uno la
pasa a una persona y uno resume.

Un modelo de lenguaje contesta bien redactado aunque la búsqueda no haya encontrado nada. Por eso la búsqueda se mide
aparte, con 86 preguntas fijas sobre 40 artículos. Éstas son las veces que el artículo correcto salió entre los tres
primeros:

| | Con las palabras del artículo | Con otras palabras |
|---|---:|---:|
| Sólo palabras clave | 32 de 32 | 0 de 32 |
| El modelo en uso, `nomic-embed-text` | 32 de 32 | 5 de 32 |
| El candidato, `bge-m3` | 32 de 32 | 27 de 32 |
| Control: vectores revueltos | 1 de 32 | 6 de 32 |

Cuando la gente pregunta con otras palabras, el modelo en uso no le gana al control. Leyendo unas cuantas respuestas buenas
nunca se habría visto. [El informe completo](docs/evaluacion_rag.md).

La evaluación corre en cada cambio y lo puede frenar. También corre con sabotajes a propósito: vectores revueltos, búsqueda
al azar y cifras alteradas. Si una versión saboteada pasa, la que está mal es la medición.

## Mídelo con tus artículos

Antes de ponerle un asistente a tus documentos, averigua si la búsqueda los encuentra. Hacen falta una carpeta con archivos
`.md` o `.txt`, uno por tema, y un CSV con dos columnas: `pregunta`, como la haría un cliente, y `articulo`, el archivo que la
responde. Déjala vacía si ninguno la responde.

```bash
ollama pull bge-m3
PYTHONPATH=src python -m callforge.evaluation.own articulos/ preguntas.csv --modelo bge-m3 --salida resultado.csv
```

Dice cuántas veces salió el artículo correcto entre los tres primeros, con palabras solas y con cada modelo, y lista lo que no
encontró. También repite la cuenta con los vectores revueltos: lo que siga saliendo bien ahí es suerte. Todo corre en tu
equipo. Con los 40 artículos de este repositorio da las mismas cifras que el informe.

## Qué trae

| | |
|---|---|
| Dos motores para cada turno | Una máquina de estados sin marco, que es la de siempre, y un adaptador de LangGraph. 28 escenarios comprueban que los dos toman el mismo camino |
| Una cadena de proveedores | Groq, luego Ollama y al final uno determinista. El cliente siempre recibe algo, y las pruebas corren sin internet |
| Cuándo llamar a una persona | Lo decide una política aparte, no el agente |
| Varias empresas a la vez | Cada una ve sólo lo suyo, con su propia llave |
| Voz | Whisper, que corre en Groq, para escuchar. Kokoro, en un procesador normal, para hablar |
| Pruebas | [94 reglas de negocio](docs/reglas.md), cada una con la suya. 347 pruebas corren sin internet, y el CI agrega PostgreSQL |

## Lo que no es

- **No ha atendido clientes reales.** 38 de los 40 artículos son sintéticos.
- **El cambio a `bge-m3` está recomendado, no hecho.** Sus 27 de 32 son sin parecido mínimo. Con el de hoy (0.55)
  encontraría 13 de 32, así que hay que ajustarlo otra vez y recalcular los vectores de cada cliente.
- **Ningún parecido mínimo separa del todo** lo que los artículos cubren de lo que no.
- **WhatsApp y correo no están conectados.** El chat web sí.

Cómo levantarlo, la arquitectura y los ejemplos están en el [README en inglés](README.md#quick-start).

## Licencia

MIT. Ver [LICENSE](LICENSE).
