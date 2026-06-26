# Transmisión de Imágenes con LoRa para Monitorización de Emergencias

Código fuente y datos procesados del trabajo de titulación:

**"Evaluación de la Transmisión de Imágenes mediante tecnología LoRa para la monitorización de eventos de emergencia"**
Universidad de Cuenca — Ingeniería en Telecomunicaciones
Autores: Carlos Martín Vinces Segovia & Ramón Chávez Erick Alexander
Director: Ing. Santiago Renán González Martínez, Ph.D.

---

## Descripción general

Este repositorio contiene todos los scripts y datos procesados de las tres fases experimentales del trabajo de titulación, que evalúa la viabilidad de transmitir imágenes comprimidas sobre LoRa (ISM 915 MHz) para la monitorización de eventos de emergencia (incendios forestales, deslizamientos de tierra).

### Hardware utilizado

| Componente | Modelo |
|---|---|
| Nodo transmisor | Raspberry Pi 3 Model B+ |
| Cámara | Raspberry Pi Camera Module V2 (Sony IMX219, 8 MP) |
| Radio LoRa | Adafruit LoRa Radio Bonnet (RFM95W, 915 MHz) |
| Gateway | Heltec HT-M7603 (SX1303, 8 canales) |

---

## Estructura del repositorio

```
├── fase1_compresion/       # Fase 1 — Capa de aplicación: benchmark de compresión
├── fase2_transporte/       # Fase 2 — Capa de transporte: protocolos de fragmentación
├── evaluacion_subjetiva/   # Evaluación subjetiva de calidad (MOS) — ES1 y ES2
└── datos/                  # Resultados procesados (CSV) de todas las fases
    ├── fase1/              # Métricas de compresión Fase 1
    └── fase2/              # Métricas de transporte, logs TX, imágenes de casos parciales
```

---

## Fase 1 — Capa de aplicación (`fase1_compresion/`)

Compara cuatro métodos de compresión (JPEG, WebP, ROI-HSV, ROI-YOLO) sobre 9 imágenes de tres escenarios de emergencia (Alta Luminancia, Baja Luminancia, Con Interferentes) a 480×320 px.

**Resultado:** ROI-HSV con Q=30 es el algoritmo ganador — comprime imágenes de 90 KB a 0,85–2,15 KB (ahorro del 97–99 %) en ~0,08 s sobre la Raspberry Pi.

### Ejecución

```bash
# Requiere: modelos/fire_yolov8n.pt en el directorio padre
pip install opencv-python pillow numpy scikit-image ultralytics
python compresion_total.py
```

Los resultados se escriben en `datos/fase1/metricas_tesis.csv`.

---

## Fase 2 — Capa de transporte (`fase2_transporte/`)

Compara dos protocolos de fragmentación y entrega sobre LoRa, usando las imágenes ROI-HSV Q=30 como entrada:

| Protocolo | Descripción | SF | BW | MTU |
|---|---|---|---|---|
| **MPLR** | Ráfaga + ACK de vector de bits (retransmisión selectiva) | SF8 | 500 kHz | 248 B |
| **ARQ** | Stop-and-Wait por fragmento | SF10 | 125 kHz | 111 B |

### Formato de cabecera de fragmento

```
[img_id: 1B] [seq_num: 2B big-endian] [total_frags: 2B big-endian]  →  5 bytes
```

El protocolo se codifica en el bit alto de `img_id`: `MPLR → img_id = iter`, `ARQ → img_id = 0x80 | iter`.

### Ejecutar una campaña de medición

```bash
# En el PC (receptor) — iniciar primero:
python maestro_receptor.py --out-dir resultados/

# En la Raspberry Pi (transmisor):
python maestro_transmisor.py imagenes/roi/AL_im1.jpeg_30.webp --modo-distancia corta --iteraciones 30
```

### Dependencias (Raspberry Pi)

```bash
pip install -r requirements_pi.txt
```

> **Nota:** `adafruit_rfm9x` v2.2.25 antepone una cabecera RadioHead de 4 bytes `[0xFF, 0xFF, 0x00, 0x00]` a cada paquete. Configurar sync word a `0x34` (LoRaWAN público) mediante `rfm._write_u8(0x39, 0x34)` para compatibilidad con el gateway Heltec.

---

## Evaluación subjetiva (`evaluacion_subjetiva/`)

Encuestas MOS (Mean Opinion Score) para evaluar la calidad visual de las imágenes comprimidas en Fase 1.

- `analisis_mos.py` — Análisis ES1 (panel público general)
- `analisis_mos_es2.py` — Análisis ES2 (panel dividido: estudiantes y expertos)
- `generar_figura_mos_pub.py` — Figura MOS para publicación
- `es1_datos/` — Respuestas de la encuesta ES1 (CSV) y figuras
- `es2_datos/` — Respuestas de la encuesta ES2 (CSV) y figuras

---

## Datos (`datos/`)

| Archivo | Descripción |
|---|---|
| `datos/fase1/metricas_tesis.csv` | Fase 1: CR, PSNR, SSIM y tiempo de compresión por método, imagen y calidad |
| `datos/fase2/dataset_maestro_full.csv` | Fase 2: métricas RX consolidadas (PDR, latencia, RSSI, SNR) |
| `datos/fase2/tablas/tabla_agregada.csv` | Fase 2: tabla resumen agregada por protocolo y modo de distancia |
| `datos/fase2/tx/` | Fase 2: CSVs del lado TX (retransmisiones, throughput, ToA) |
| `datos/fase2/imagenes_parciales/` | Fase 2: imágenes de casos de estudio con entrega parcial |

> Los datos brutos de campaña (imágenes recibidas por ejecución) y los pesos del modelo YOLOv8 (`fire_yolov8n.pt`) no se incluyen por su tamaño. El modelo está disponible en [Ultralytics YOLOv8](https://github.com/ultralytics/ultralytics).

---

## Cita

Si utilizas este código o datos, cita el trabajo de titulación (referencia completa pendiente de publicación en el repositorio institucional de la Universidad de Cuenca).
