"""
knowledge_store.py
Capa de abstracción para la base de conocimiento de ejemplos corregidos.
Backend actual: JSON local.
Para migrar a PostgreSQL en el futuro, reemplazá únicamente este archivo
manteniendo la misma interfaz pública (métodos save, search, all, count).
"""

import json
import os
import math
from datetime import datetime
from typing import Optional

# ---------------------------------------------------------------------------
# Ruta del archivo JSON
# ---------------------------------------------------------------------------
_DEFAULT_PATH = os.path.join(os.path.dirname(__file__), "data", "knowledge_store.json")


# ---------------------------------------------------------------------------
# Helpers TF-IDF simples (sin dependencias externas)
# ---------------------------------------------------------------------------

def _tokenize(text: str) -> list[str]:
    return text.lower().split()

def _tf(tokens: list[str]) -> dict[str, float]:
    freq: dict[str, int] = {}
    for t in tokens:
        freq[t] = freq.get(t, 0) + 1
    return {k: v / len(tokens) for k, v in freq.items()} if tokens else {}

def _idf(term: str, docs: list[list[str]]) -> float:
    n_docs = len(docs)
    n_with_term = sum(1 for d in docs if term in d)
    return math.log((n_docs + 1) / (n_with_term + 1)) + 1

def _tfidf_similarity(query: str, candidate: str, all_docs: list[str]) -> float:
    """Similaridad coseno TF-IDF entre query y candidate."""
    tokenized_docs = [_tokenize(d) for d in all_docs]
    q_tokens = _tokenize(query)
    c_tokens = _tokenize(candidate)
    vocab = set(q_tokens) | set(c_tokens)

    def vec(tokens):
        tf = _tf(tokens)
        return {t: tf.get(t, 0) * _idf(t, tokenized_docs) for t in vocab}

    q_vec = vec(q_tokens)
    c_vec = vec(c_tokens)

    dot    = sum(q_vec[t] * c_vec[t] for t in vocab)
    norm_q = math.sqrt(sum(v ** 2 for v in q_vec.values()))
    norm_c = math.sqrt(sum(v ** 2 for v in c_vec.values()))

    if norm_q == 0 or norm_c == 0:
        return 0.0
    return dot / (norm_q * norm_c)


# ---------------------------------------------------------------------------
# KnowledgeStore
# ---------------------------------------------------------------------------

class KnowledgeStore:
    """
    Almacena y recupera ejemplos de facturas corregidas por humanos.

    Estructura de cada ejemplo en el JSON:
    {
        "id":               str (timestamp),
        "source_text":      str (texto extraído del PDF),
        "corrected_fields": dict (campos correctos validados por el humano),
        "filename":         str (nombre del archivo original),
        "created_at":       str (ISO 8601)
    }

    Interfaz pública (no cambiar al migrar a Postgres):
        store.save(source_text, corrected_fields, filename) -> str
        store.search(query_text, top_k)                     -> list[dict]
        store.all()                                         -> list[dict]
        store.count()                                       -> int
    """

    def __init__(self, path: Optional[str] = None):
        self.path = path or _DEFAULT_PATH
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._data: list[dict] = []
        self._load()

    # ------------------------------------------------------------------
    # Persistencia
    # ------------------------------------------------------------------

    def _load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    self._data = json.load(f)
            except (json.JSONDecodeError, IOError):
                self._data = []

    def _flush(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)

    # ------------------------------------------------------------------
    # Interfaz pública
    # ------------------------------------------------------------------

    def save(self, source_text: str, corrected_fields: dict, filename: str = "") -> str:
        """
        Guarda un ejemplo corregido. Retorna el id asignado.
        """
        example_id = datetime.utcnow().strftime("%Y%m%d%H%M%S%f")
        record = {
            "id":               example_id,
            "source_text":      source_text,
            "corrected_fields": corrected_fields,
            "filename":         filename,
            "created_at":       datetime.utcnow().isoformat()
        }
        self._data.append(record)
        self._flush()
        return example_id

    def search(self, query_text: str, top_k: int = 5) -> list[dict]:
        """
        Retorna los top_k ejemplos más similares al texto de la factura.
        Usa TF-IDF coseno sobre source_text.
        """
        if not self._data:
            return []

        all_texts = [ex["source_text"] for ex in self._data]
        scored = []
        for ex in self._data:
            score = _tfidf_similarity(query_text, ex["source_text"], all_texts)
            scored.append((score, ex))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [ex for _, ex in scored[:top_k]]

    def all(self) -> list[dict]:
        """Retorna todos los ejemplos almacenados."""
        return list(self._data)

    def count(self) -> int:
        """Retorna la cantidad de ejemplos almacenados."""
        return len(self._data)

    # ------------------------------------------------------------------
    # Formateo de few-shot para incluir en el prompt
    # ------------------------------------------------------------------

    def format_few_shot(self, query_text: str, top_k: int = 3) -> str:
        """
        Retorna un bloque de texto con ejemplos similares formateados
        para incluir en el prompt de Ollama.
        """
        examples = self.search(query_text, top_k=top_k)
        if not examples:
            return ""

        lines = ["--- EJEMPLOS DE FACTURAS CORREGIDAS PREVIAMENTE ---"]
        for i, ex in enumerate(examples, 1):
            lines.append(f"\nEjemplo {i} ({ex.get('filename', '')}):")
            lines.append("Campos correctos:")
            lines.append(json.dumps(ex["corrected_fields"], ensure_ascii=False, indent=2))
        lines.append("--- FIN DE EJEMPLOS ---\n")
        return "\n".join(lines)
