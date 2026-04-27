import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

DIR_PROCESAR   = DATA_DIR / "Procesar"
DIR_PROCESADAS = DATA_DIR / "Procesadas"
DIR_REVISAR    = DATA_DIR / "Revisar"

EXCEL_REPORT_PATH = BASE_DIR / "Procesamiento_de_facturas.xlsx"

SHEET_FACTURAS = "Facturas"
SHEET_ITEMS    = "Items"

# Aseguramos que los directorios existan
for directory in [DIR_PROCESAR, DIR_PROCESADAS, DIR_REVISAR]:
    os.makedirs(directory, exist_ok=True)
