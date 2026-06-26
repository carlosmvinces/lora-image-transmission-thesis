"""
Detección de ROI con YOLOv8 — ultralytics directo con .pt local
================================================================
Versión compatible con Python 3.13 (NO requiere 'inference' de Roboflow).

Reemplaza detectar_fuego_multiespacio() en metricas_tesis.py.
Contrato de retorno idéntico:
    (x, y, w, h)  si se detecta fuego o humo
    None           si no hay detecciones válidas

Modelo usado:
    fire_yolov8n.pt  — YOLOv8n entrenado sobre ~3884 imágenes de fuego/humo
    Fuente: github.com/luminous0219/fire-and-smoke-detection-yolov8

Instalación (una sola vez):
    pip install ultralytics

Descarga del .pt (una sola vez, desde el navegador):
    https://github.com/luminous0219/fire-and-smoke-detection-yolov8/raw/main/best.pt
    → Renombrar a fire_yolov8n.pt y colocarlo en la carpeta 'modelos'
"""

import sys
import os
import cv2
import numpy as np
from pathlib import Path
from ultralytics import YOLO


# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURACIÓN
# ══════════════════════════════════════════════════════════════════════════════

# Ruta al archivo .pt descargado manualmente.
RUTA_MODELO = Path(
    r"C:\Users\marti\Documents\Universidad\TESIS\codigos\modelos\fire_o4uhv_best.pt"
)

# Confianza mínima para aceptar una detección (0.0 – 1.0).
# 0.35 captura fuego pequeño sin disparar demasiados falsos positivos.
CONFIDENCE = 0.35

# IoU para Non-Maximum Suppression: elimina bboxes muy solapados.
IOU_THRESH = 0.50

# Clases que se consideran zona de fuego.
# El modelo tiene exactamente dos clases: "fire" y "smoke".
# Cambia a {"fire"} si quieres ignorar humo al definir la ROI.
CLASES_VALIDAS = {"fire", "smoke"}


# ══════════════════════════════════════════════════════════════════════════════
# CARGA DEL MODELO — singleton (se carga una sola vez por sesión)
# ══════════════════════════════════════════════════════════════════════════════

_modelo = None


def _get_model() -> YOLO:
    """
    Carga el modelo YOLOv8 desde el .pt local la primera vez y lo
    reutiliza en llamadas posteriores (no recarga en cada imagen).

    Lanza FileNotFoundError si RUTA_MODELO no existe, con instrucciones
    claras de cómo descargarlo.
    """
    global _modelo

    if _modelo is not None:
        return _modelo

    if not RUTA_MODELO.exists():
        raise FileNotFoundError(
            f"\n[ERROR] No se encontró el modelo en:\n  {RUTA_MODELO}\n\n"
            "Descárgalo desde el navegador:\n"
            "  https://github.com/luminous0219/fire-and-smoke-detection-yolov8/raw/main/best.pt\n"
            "Renómbralo a fire_yolov8n.pt y colócalo en la carpeta 'modelos'.\n"
        )

    print(f"[YOLO] Cargando modelo desde: {RUTA_MODELO}")
    _modelo = YOLO(str(RUTA_MODELO))
    print(f"[YOLO] Modelo listo — clases: {_modelo.names}")
    return _modelo


# ══════════════════════════════════════════════════════════════════════════════
# FUNCIÓN PRINCIPAL — mismo contrato que detectar_fuego_multiespacio()
# ══════════════════════════════════════════════════════════════════════════════

def detectar_fuego_yolo(img_bgr: np.ndarray,
                         confidence: float = CONFIDENCE,
                         iou_threshold: float = IOU_THRESH,
                         clases_validas: set = CLASES_VALIDAS):
    """
    Detecta fuego/humo en una imagen BGR usando YOLOv8 con un .pt local.
    Corre completamente offline, sin conexión a internet.

    Parámetros
    ----------
    img_bgr        : imagen BGR (numpy array uint8) leída con cv2.imread
    confidence     : confianza mínima para aceptar una detección
    iou_threshold  : umbral IoU para NMS
    clases_validas : nombres de clase a considerar como zona de fuego.
                     Si es None o vacío, acepta todas las clases del modelo.

    Retorna
    -------
    (x, y, w, h)  bounding box unificado en formato OpenCV
                  (esquina superior izquierda + ancho + alto).
    None          si no hay detecciones válidas.

    Nota sobre coordenadas
    ----------------------
    ultralytics devuelve xyxy (x_min, y_min, x_max, y_max).
    Esta función convierte al formato (x_min, y_min, w, h) que usa
    el resto de metricas_tesis.py y comprimir_roi().
    """
    modelo = _get_model()

    # Inferencia local — verbose=False suprime el log de ultralytics por imagen
    resultados = modelo.predict(
        source  = img_bgr,
        conf    = confidence,
        iou     = iou_threshold,
        verbose = False,
    )

    if not resultados or len(resultados[0].boxes) == 0:
        return None

    boxes = resultados[0].boxes
    names = modelo.names

    # ── Filtrar por clase y convertir coordenadas ──────────────────────────────
    bboxes = []
    for i in range(len(boxes)):
        clase_id   = int(boxes.cls[i].item())
        clase_name = names[clase_id].lower()

        if clases_validas and clase_name not in {c.lower() for c in clases_validas}:
            continue

        # ultralytics entrega xyxy absoluto (píxeles)
        x1, y1, x2, y2 = boxes.xyxy[i].tolist()
        x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)

        # Clip a bordes de imagen
        img_h, img_w = img_bgr.shape[:2]
        x1 = max(0, min(x1, img_w - 1))
        y1 = max(0, min(y1, img_h - 1))
        x2 = max(x1 + 1, min(x2, img_w))
        y2 = max(y1 + 1, min(y2, img_h))

        bboxes.append((x1, y1, x2, y2))

    if not bboxes:
        return None

    # ── Bounding box unificado que engloba TODAS las detecciones ─────────────
    x_min = min(b[0] for b in bboxes)
    y_min = min(b[1] for b in bboxes)
    x_max = max(b[2] for b in bboxes)
    y_max = max(b[3] for b in bboxes)

    return (x_min, y_min, x_max - x_min, y_max - y_min)


# ══════════════════════════════════════════════════════════════════════════════
# PRUEBA RÁPIDA
# Uso: python detector_yolo.py ruta\a\imagen.bmp
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python detector_yolo.py <imagen.bmp>")
        sys.exit(1)

    ruta = sys.argv[1]
    img  = cv2.imread(ruta)

    if img is None:
        print(f"[ERROR] No se pudo leer: {ruta}")
        sys.exit(1)

    print(f"Imagen: {ruta}  ({img.shape[1]}×{img.shape[0]} px)")

    roi = detectar_fuego_yolo(img)

    if roi:
        x, y, w, h = roi
        print(f"✅ ROI detectada → x={x}  y={y}  w={w}  h={h}")

        vis = img.copy()
        cv2.rectangle(vis, (x, y), (x + w, y + h), (0, 140, 255), 2)
        cv2.putText(vis, "FUEGO/HUMO", (x, max(y - 8, 12)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 140, 255), 2,
                    cv2.LINE_AA)

        base   = os.path.splitext(ruta)[0]
        salida = base + "_yolo_roi.png"
        cv2.imwrite(salida, vis)
        print(f"Imagen anotada guardada → {salida}")
    else:
        print("⚠  No se detectó fuego ni humo.")