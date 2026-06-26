# LoRa Image Transmission for Emergency Monitoring

Supplementary code and data for the bachelor's thesis:

**"Evaluación de la Transmisión de Imágenes mediante tecnología LoRa para la monitorización de eventos de emergencia"**
Universidad de Cuenca — Ingeniería en Telecomunicaciones
Authors: Carlos Martín Vinces Segovia & Ramón Chávez Erick Alexander
Advisor: Ing. Santiago Renán González Martínez, Ph.D.

---

## Overview

This repository contains all scripts and processed data for the three experimental phases of the thesis, which evaluates the feasibility of transmitting compressed images over LoRa (ISM 915 MHz) for emergency event monitoring (forest fires, landslides).

### Hardware

| Component | Model |
|---|---|
| Transmitter | Raspberry Pi 3 Model B+ |
| Camera | Raspberry Pi Camera Module V2 (Sony IMX219, 8 MP) |
| LoRa radio | Adafruit LoRa Radio Bonnet (RFM95W, 915 MHz) |
| Gateway | Heltec HT-M7603 (SX1303, 8 channels) |

---

## Repository Structure

```
├── fase1_compresion/       # Phase 1 — Application Layer compression benchmark
├── fase2_transporte/       # Phase 2 — Transport Layer fragmentation protocols
├── evaluacion_subjetiva/   # MOS subjective quality evaluation (ES1 & ES2)
└── datos/                  # Processed results (CSV) for all phases
    ├── fase1/              # Phase 1 compression metrics
    └── fase2/              # Phase 2 transport metrics, TX logs, case study images
```

---

## Phase 1 — Application Layer (`fase1_compresion/`)

Benchmarks four compression methods (JPEG, WebP, ROI-HSV, ROI-YOLO) on 9 images across three emergency scenarios (Alta Luminancia, Baja Luminancia, Con Interferentes) at 480×320 px.

**Winner:** ROI-HSV at Q=30 — compresses 90 KB images to 0.85–2.15 KB (~97–99% saving) in ~0.08 s on a Raspberry Pi.

### Run

```bash
# Requires: modelos/fire_yolov8n.pt in the parent directory
pip install opencv-python pillow numpy scikit-image ultralytics
python compresion_total.py
```

Results are written to `datos/fase1/metricas_tesis.csv`.

---

## Phase 2 — Transport Layer (`fase2_transporte/`)

Compares two fragmentation/delivery protocols over LoRa using ROI-HSV Q=30 images as input:

| Protocol | Description | SF | BW | MTU |
|---|---|---|---|---|
| **MPLR** | Burst + Bit-Vector ACK (selective retransmission) | SF8 | 500 kHz | 248 B |
| **ARQ** | Stop-and-Wait per fragment | SF10 | 125 kHz | 111 B |

### Fragment header format

```
[img_id: 1B] [seq_num: 2B big-endian] [total_frags: 2B big-endian]  →  5 bytes
```

Protocol is encoded in the high bit of `img_id`: `MPLR → img_id = iter`, `ARQ → img_id = 0x80 | iter`.

### Run a measurement campaign

```bash
# On PC (receiver) — start first:
python maestro_receptor.py --out-dir resultados/

# On Raspberry Pi (transmitter):
python maestro_transmisor.py imagenes/roi/AL_im1.jpeg_30.webp --modo-distancia corta --iteraciones 30
```

### Dependencies (Raspberry Pi)

```bash
pip install -r requirements_pi.txt
```

> **Note:** `adafruit_rfm9x` v2.2.25 prepends a 4-byte RadioHead header `[0xFF, 0xFF, 0x00, 0x00]` to every packet. Set sync word to `0x34` (LoRaWAN public) via `rfm._write_u8(0x39, 0x34)` to match the Heltec gateway.

---

## Subjective Evaluation (`evaluacion_subjetiva/`)

MOS (Mean Opinion Score) surveys for Phase 1 compressed image quality.

- `analisis_mos.py` — ES1 analysis (general public panel)
- `analisis_mos_es2.py` — ES2 analysis (split by student/expert panels)
- `generar_figura_mos_pub.py` — publication-ready MOS figure
- `es1_datos/` — ES1 survey responses (CSV)
- `es2_datos/` — ES2 survey responses (CSV) + generated figures

---

## Data (`datos/`)

| File | Description |
|---|---|
| `datos/fase1/metricas_tesis.csv` | Phase 1: CR, PSNR, SSIM, compression time per method/image/quality |
| `datos/fase2/dataset_maestro_full.csv` | Phase 2: consolidated RX metrics (PDR, latency, RSSI, SNR) |
| `datos/fase2/tablas/tabla_agregada.csv` | Phase 2: aggregated summary table (per protocol × distance mode) |
| `datos/fase2/tx/` | Phase 2: TX-side CSVs (retransmissions, throughput, ToA) |
| `datos/fase2/imagenes_parciales/` | Phase 2: partial-delivery case study images and analysis |

> The raw campaign data (received images per run) and the YOLOv8 model weights (`fire_yolov8n.pt`) are not included due to size. The model is available at [Ultralytics YOLOv8](https://github.com/ultralytics/ultralytics).

---

## Citation

If you use this code or data, please cite the thesis (full reference pending publication in the Universidad de Cuenca institutional repository).
