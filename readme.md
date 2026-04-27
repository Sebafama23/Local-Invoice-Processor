# Local Invoice Processor (Argentina) 🇦🇷

Un pipeline automatizado y 100% local para el procesamiento de facturas electrónicas argentinas (AFIP/ARCA). Utiliza inteligencia artificial mediante modelos locales (Ollama) para extraer con precisión la cabecera y los ítems de las facturas, exportando los resultados a un archivo Excel consolidado.

## 🚀 Características Principales

- **Procesamiento 100% Local**: Funciona offline utilizando Ollama, garantizando la privacidad absoluta de los datos financieros.
- **Doble Extracción (Híbrida)**: Prioriza la extracción de texto nativo de PDFs (vía `pdfplumber`) por velocidad, y cae automáticamente en Visión Artificial OCR (`PyMuPDF` + `Pillow` + Modelos VL) si detecta documentos escaneados.
- **Base de Conocimiento (Few-Shot)**: Incorpora un sistema de memoria vectorial TF-IDF que busca ejemplos previos validados para enseñarle al modelo cómo extraer casos difíciles en tiempo real.
- **Exportación Estructurada**: Genera un archivo Excel (`.xlsx`) dividido en dos hojas relacionales: Cabeceras y Detalles (Ítems).
- **Gestión Automática de Archivos**: Clasifica automáticamente los archivos procesados moviéndolos a carpetas de "Procesadas" o "Revisar" (en caso de baja confianza).

## 🧩 Arquitectura y Componentes

El proyecto está dividido en los siguientes módulos:

- `main.py`: El orquestador principal del pipeline. Monitorea la carpeta, decide el método de extracción (Texto vs Imagen), consulta a la IA, parsea los JSON y escribe en el Excel.
- `config.py`: Gestor de configuraciones y creación automática de la estructura de directorios (`data/Procesar`, `data/Procesadas`, `data/Revisar`).
- `knowledge_store.py`: Capa de abstracción para la base de conocimiento local (almacenada en JSON). Ejecuta cálculos matemáticos de similitud (TF-IDF Coseno) para inyectar dinámicamente ejemplos corregidos en los prompts de la IA.
- `requirements.txt`: Listado estricto de dependencias de Python necesarias.
- `.env`: Archivo de variables de entorno para configurar la conexión a Ollama y el modelo deseado (ej. `gemma3:4b` o `qwen2.5-vl:3b`).

## ⚙️ Requisitos y Configuración

### 1. Dependencias del Sistema
- **Python 3.11+**
- **Ollama** instalado y corriendo en tu máquina local.

### 2. Modelos de Ollama
Debes tener descargado en Ollama el modelo que vayas a utilizar. Por defecto, el `.env` o el script apuntan a modelos como `gemma3:4b` o `qwen2.5vl:3b`.
Para descargarlos, ejecuta en tu terminal:
```bash
ollama run gemma3:4b
```
*(Nota: Si procesas imágenes escaneadas sin texto, asegúrate de usar un modelo VL - Vision Language).*

### 3. Instalación de Librerías
Clona este repositorio, crea un entorno virtual (recomendado) e instala las dependencias:
```bash
pip install -r requirements.txt
```

### 4. Entorno
Asegúrate de que tu archivo `.env` contenga las configuraciones correctas de tu instancia:
```env
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=gemma3:4b
```

## 🏃‍♂️ Cómo Funciona (Workflow)

1. **Monitoreo**: Inicia el pipeline ejecutando `python main.py`. El script quedará escuchando en bucle.
2. **Ingreso**: Coloca tus facturas en formato `.pdf` dentro de la carpeta `data/Procesar`.
3. **Parseo**: El sistema detecta el archivo. Si tiene texto seleccionable (más de 80 caracteres), extrae la data. Si es un scan, lo renderiza como imagen en base64.
4. **Inteligencia**: Se hacen dos llamados a Ollama:
   - **Cabecera**: Utilizando la *Knowledge Base* para inyectar ejemplos similares y extraer campos clave.
   - **Ítems**: Para listar en un array todos los conceptos y montos de la factura.
5. **Salida**: Los datos se inyectan sin pisar información en `Procesamiento_de_facturas.xlsx`.
6. **Clasificación**: El PDF original se mueve a `data/Procesadas` (Éxito) o a `data/Revisar` (Si falló la validación o la IA devolvió un JSON roto).

## 🔮 Próximamente

- **Interfaz Gráfica (Gradio)**: Estamos en aras de desarrollar una UI intuitiva impulsada por Gradio para operar este Local Invoice Processor. Esto permitirá a los usuarios subir facturas arrastrando y soltando, visualizar las extracciones de la IA en tiempo real, corregir campos erróneos manualmente y alimentar la Base de Conocimiento (Knowledge Store) directamente desde el navegador con un enfoque "Human-in-the-Loop".
