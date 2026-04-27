"""
Pipeline de procesamiento de facturas electrónicas argentinas.
Stack:  pdfplumber (extracción de texto)
      + Qwen2.5-VL vía Ollama (parseo de cabecera + ítems)
      + KnowledgeStore (few-shot con ejemplos corregidos)
Salida: Procesamiento_de_facturas.xlsx
        ├── Hoja "Facturas"  — una fila por factura (cabecera)
        └── Hoja "Items"     — una fila por ítem/concepto
"""

import os
import gc
import json
import time
import shutil
import re
import base64
from io import BytesIO

import pandas as pd
import requests
import pdfplumber
import fitz
from PIL import Image
from openpyxl import load_workbook
from dotenv import load_dotenv

import config
from knowledge_store import KnowledgeStore

load_dotenv()

# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL    = os.getenv("OLLAMA_MODEL", "qwen2.5vl:3b")

SCAN_DPI       = 150
SCAN_MAX_WIDTH = 1200

store = KnowledgeStore()


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """Sos un asistente especializado en facturas electrónicas argentinas (AFIP/ARCA).
Tu única tarea es extraer campos de facturas y devolverlos como JSON puro.
Nunca agregues texto fuera del JSON. Si un campo no está presente, usá null.
Conocés perfectamente la estructura de facturas A, B, C, NC, ND y recibos argentinos."""

# --- Prompt cabecera -------------------------------------------------------
HEADER_PROMPT = """Extraé los campos de CABECERA de la factura y devolvé ÚNICAMENTE el objeto JSON, sin markdown, sin explicaciones.
Los campos de ítems/conceptos NO van aquí.

{few_shot}

{{
  "tipo_comprobante":          "FACTURA A / B / C, NOTA DE CRÉDITO A / B / C, NOTA DE DÉBITO, RECIBO, etc.",
  "nro_factura":               "Número completo, ej: 0001-00001234",
  "fecha_emision":             "DD/MM/AAAA",
  "fecha_vencimiento_pago":    "DD/MM/AAAA o null",
  "emisor_razon_social":       "Razón social del emisor / vendedor",
  "emisor_cuit":               "CUIT del emisor, ej: 30-12345678-9",
  "emisor_condicion_iva":      "Responsable Inscripto, Monotributista, Exento, etc.",
  "receptor_razon_social":     "Razón social del receptor / comprador",
  "receptor_cuit":             "CUIT del receptor o null",
  "receptor_condicion_iva":    "Condición IVA del receptor",
  "periodo_desde":             "DD/MM/AAAA o null",
  "periodo_hasta":             "DD/MM/AAAA o null",
  "cantidad_de_conceptos":     "Número entero — cantidad de ítems/líneas en el detalle",
  "importe_neto_gravado_21":   "Base imponible al 21% (número sin $)",
  "importe_neto_gravado_105":  "Base imponible al 10.5% (número sin $)",
  "importe_neto_gravado_27":   "Base imponible al 27% (número sin $)",
  "no_gravado":                "Importe no gravado (número sin $)",
  "exento":                    "Importe exento (número sin $)",
  "percepciones_iva":          "Percepciones IVA (número sin $) o null",
  "percepciones_iibb":         "Percepciones IIBB (número sin $) o null",
  "iva_21":                    "Importe IVA 21% (número sin $)",
  "iva_105":                   "Importe IVA 10.5% (número sin $)",
  "iva_27":                    "Importe IVA 27% (número sin $)",
  "total":                     "Importe TOTAL (número sin $)",
  "cae":                       "CAE de 14 dígitos",
  "cae_vencimiento":           "DD/MM/AAAA"
}}

FACTURA:
"""

# --- Prompt ítems ----------------------------------------------------------
ITEMS_PROMPT = """Extraé TODOS los ítems/conceptos del detalle de la factura.
Devolvé ÚNICAMENTE un array JSON con un objeto por ítem, sin markdown, sin explicaciones.
Si un campo no está en la factura, usá null.

[
  {{
    "concepto":        "Descripción del ítem o servicio",
    "precio_unitario": "Precio por unidad (número sin $) o null si no figura",
    "total_final":     "Total de la línea (número sin $)"
  }}
]

FACTURA:
"""


# ---------------------------------------------------------------------------
# Columnas del Excel
# ---------------------------------------------------------------------------
COLS_FACTURAS = [
    "archivo_origen",
    "tipo_comprobante",
    "nro_factura",
    "fecha_emision",
    "fecha_vencimiento_pago",
    "emisor_razon_social",
    "emisor_cuit",
    "emisor_condicion_iva",
    "receptor_razon_social",
    "receptor_cuit",
    "receptor_condicion_iva",
    "periodo_desde",
    "periodo_hasta",
    "cantidad_de_conceptos",
    "importe_neto_gravado_21",
    "importe_neto_gravado_105",
    "importe_neto_gravado_27",
    "no_gravado",
    "exento",
    "percepciones_iva",
    "percepciones_iibb",
    "iva_21",
    "iva_105",
    "iva_27",
    "total",
    "cae",
    "cae_vencimiento",
]

COLS_ITEMS = [
    "nro_factura",
    "emisor",
    "fecha",
    "concepto",
    "precio_unitario",
    "total_final",
]


# ---------------------------------------------------------------------------
# Extracción de texto del PDF
# ---------------------------------------------------------------------------

def extract_text_from_pdf(file_path: str) -> str | None:
    try:
        with pdfplumber.open(file_path) as pdf:
            pages_text = [p.extract_text() for p in pdf.pages[:2] if p.extract_text()]
            text = "\n".join(pages_text).strip()
        return text if len(text) >= 80 else None
    except Exception as e:
        print(f"  [pdfplumber] Error: {e}")
        return None


def pdf_to_base64_image(file_path: str) -> str | None:
    try:
        doc  = fitz.open(file_path)
        page = doc.load_page(0)
        pix  = page.get_pixmap(dpi=SCAN_DPI)
        img  = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        doc.close()
        if img.width > SCAN_MAX_WIDTH:
            ratio = SCAN_MAX_WIDTH / img.width
            img   = img.resize((SCAN_MAX_WIDTH, int(img.height * ratio)), Image.LANCZOS)
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return base64.b64encode(buf.getvalue()).decode("utf-8")
    except Exception as e:
        print(f"  [pdf_to_image] Error: {e}")
        return None


# ---------------------------------------------------------------------------
# Consultas a Ollama
# ---------------------------------------------------------------------------

def _clean_json(raw: str) -> str:
    raw = re.sub(r"^```(?:json)?", "", raw.strip(), flags=re.IGNORECASE)
    return re.sub(r"```$", "", raw.strip()).strip()


def _post_ollama(payload: dict) -> str | None:
    url = f"{OLLAMA_BASE_URL}/api/generate"
    try:
        r = requests.post(url, json=payload, timeout=120)
        r.raise_for_status()
        return r.json().get("response", "").strip()
    except requests.exceptions.ConnectionError:
        print(f"  [Ollama] No se pudo conectar a {url}.")
        return None
    except requests.exceptions.Timeout:
        print("  [Ollama] Timeout.")
        return None
    except Exception as e:
        print(f"  [Ollama] Error: {e}")
        return None


def query_header(source: str, image_b64: str | None = None) -> dict | None:
    """Extrae los campos de cabecera. Usa few-shot del KnowledgeStore."""
    few_shot = store.format_few_shot(source, top_k=3)
    prompt_text = HEADER_PROMPT.format(few_shot=few_shot) + source

    payload = {
        "model":  OLLAMA_MODEL,
        "system": SYSTEM_PROMPT,
        "prompt": prompt_text,
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 1024},
    }
    if image_b64:
        payload["images"] = [image_b64]

    raw = _post_ollama(payload)
    if not raw:
        return None
    try:
        return json.loads(_clean_json(raw))
    except json.JSONDecodeError:
        print(f"  [header] JSON inválido: {raw[:300]}")
        return None


def query_items(source: str, image_b64: str | None = None) -> list[dict]:
    """Extrae el listado de ítems/conceptos de la factura."""
    payload = {
        "model":  OLLAMA_MODEL,
        "system": SYSTEM_PROMPT,
        "prompt": ITEMS_PROMPT + source,
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 1024},
    }
    if image_b64:
        payload["images"] = [image_b64]

    raw = _post_ollama(payload)
    if not raw:
        return []
    try:
        result = json.loads(_clean_json(raw))
        # El modelo podría devolver un dict con una key en vez de array
        if isinstance(result, dict):
            result = list(result.values())[0] if result else []
        return result if isinstance(result, list) else []
    except json.JSONDecodeError:
        print(f"  [items] JSON inválido: {raw[:300]}")
        return []


# ---------------------------------------------------------------------------
# Validación
# ---------------------------------------------------------------------------

def is_valid_header(data: dict) -> bool:
    if not isinstance(data, dict):
        return False
    return all(data.get(k) for k in ["nro_factura", "total", "emisor_razon_social"])


# ---------------------------------------------------------------------------
# Excel — escritura en dos hojas
# ---------------------------------------------------------------------------

def append_to_excel(header: dict, items: list[dict], filepath):
    """
    Escribe cabecera en hoja 'Facturas' e ítems en hoja 'Items'.
    Crea el archivo si no existe; si existe, agrega filas sin pisar datos.
    """
    # --- Normalizar cabecera ---
    for col in COLS_FACTURAS:
        header.setdefault(col, None)
    df_header = pd.DataFrame([header])[COLS_FACTURAS]

    # --- Normalizar ítems ---
    nro      = header.get("nro_factura")
    emisor   = header.get("emisor_razon_social")
    fecha    = header.get("fecha_emision")
    rows_items = []
    for item in items:
        rows_items.append({
            "nro_factura":    nro,
            "emisor":         emisor,
            "fecha":          fecha,
            "concepto":       item.get("concepto"),
            "precio_unitario":item.get("precio_unitario"),
            "total_final":    item.get("total_final"),
        })
    df_items = pd.DataFrame(rows_items, columns=COLS_ITEMS) if rows_items \
               else pd.DataFrame(columns=COLS_ITEMS)

    if not os.path.exists(filepath):
        # Crear archivo con ambas hojas desde cero
        with pd.ExcelWriter(filepath, engine="openpyxl") as writer:
            df_header.to_excel(writer, sheet_name=config.SHEET_FACTURAS, index=False)
            df_items.to_excel(writer,  sheet_name=config.SHEET_ITEMS,    index=False)
    else:
        # Cargar libro existente y agregar filas
        wb = load_workbook(filepath)

        _append_df_to_sheet(wb, config.SHEET_FACTURAS, df_header, COLS_FACTURAS)
        _append_df_to_sheet(wb, config.SHEET_ITEMS,    df_items,  COLS_ITEMS)

        wb.save(filepath)


def _append_df_to_sheet(wb, sheet_name: str, df: pd.DataFrame, col_order: list):
    """Agrega filas de df a la hoja sheet_name del workbook wb."""
    if sheet_name not in wb.sheetnames:
        ws = wb.create_sheet(sheet_name)
        ws.append(col_order)        # encabezados
    else:
        ws = wb[sheet_name]

    for _, row in df.iterrows():
        ws.append([row.get(c) for c in col_order])


# ---------------------------------------------------------------------------
# Mover archivos
# ---------------------------------------------------------------------------

def move_file(src: str, dest_dir, filename: str):
    dest = os.path.join(dest_dir, filename)
    if os.path.exists(dest):
        base, ext = os.path.splitext(filename)
        dest = os.path.join(dest_dir, f"{base}_{int(time.time())}{ext}")
    shutil.move(src, dest)


# ---------------------------------------------------------------------------
# Pipeline principal
# ---------------------------------------------------------------------------

def process_directory():
    files = [
        f for f in os.listdir(config.DIR_PROCESAR)
        if os.path.isfile(os.path.join(config.DIR_PROCESAR, f))
        and os.path.splitext(f)[1].lower() == ".pdf"
    ]

    if not files:
        return

    for filename in files:
        file_path = os.path.join(config.DIR_PROCESAR, filename)
        print(f"\n📄 Procesando: {filename}")

        # 1. Obtener fuente (texto o imagen)
        text      = extract_text_from_pdf(file_path)
        image_b64 = None

        if text:
            print(f"  ✏️  Texto extraído ({len(text)} chars)")
            source = text
        else:
            print("  🖼️  Scan detectado — convirtiendo a imagen")
            image_b64 = pdf_to_base64_image(file_path)
            source    = "[imagen adjunta]"

        if not text and not image_b64:
            print("  ❌ No se pudo leer el archivo.")
            move_file(file_path, config.DIR_REVISAR, filename)
            continue

        # 2. Extraer cabecera
        header = query_header(source, image_b64)

        if not header or not is_valid_header(header):
            print("  ❌ Cabecera incompleta — moviendo a Revisar.")
            move_file(file_path, config.DIR_REVISAR, filename)
            gc.collect()
            continue

        # 3. Extraer ítems
        items = query_items(source, image_b64)
        print(f"  📦 Ítems encontrados: {len(items)}")

        # Sincronizar cantidad_de_conceptos con los ítems reales extraídos
        header["cantidad_de_conceptos"] = len(items)
        header["archivo_origen"]        = filename

        # 4. Guardar en Excel
        append_to_excel(header, items, config.EXCEL_REPORT_PATH)

        nro   = header.get("nro_factura", "?")
        total = header.get("total", "?")
        print(f"  ✅ OK — Factura: {nro} | Total: ${total} | Ítems: {len(items)}")

        move_file(file_path, config.DIR_PROCESADAS, filename)
        gc.collect()


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("=" * 55)
    print("  Pipeline de Facturas Electrónicas Argentinas")
    print("=" * 55)
    print(f"  Modelo:          {OLLAMA_MODEL} vía Ollama")
    print(f"  Carpeta entrada: {config.DIR_PROCESAR}")
    print(f"  Excel salida:    {config.EXCEL_REPORT_PATH}")
    print(f"  Ejemplos en KB:  {store.count()}")
    print("  Presioná Ctrl+C para detener.")
    print("=" * 55)

    while True:
        try:
            process_directory()
            time.sleep(10)
        except KeyboardInterrupt:
            print("\n\nPipeline detenido.")
            break
        except Exception as e:
            print(f"\n[ERROR] {e}")
            time.sleep(10)
