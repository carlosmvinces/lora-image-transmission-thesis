"""
Benchmark de compresión de imágenes de incendios forestales
============================================================
Métodos evaluados:
    · JPEG       — compresión estándar sin ROI
    · WEBP       — compresión moderna sin ROI
    · ROI        — WebP con ROI determinista (PJF ∩ RGB ∩ YCbCr)
    · ROI_IA     — WebP con ROI por YOLOv8 (detector neuronal)

Modos de evaluación:
    · QUALITY    — calidad fija [15, 30, 50, 70, 90]
    · BITRATE    — tamaño objetivo [10, 30, 55, 100] KB

Estructura de archivos requerida:
    codigos/
    ├── metricas_tesis.py       ← este archivo
    ├── detector_yolo.py        ← módulo YOLOv8
    ├── modelos/
    │   └── fire_yolov8n.pt     ← pesos del modelo
    ├── banco_baseline_bmp/     ← imágenes originales
    └── resultados_compresion/
        ├── jpeg/
        ├── webp/
        ├── roi/                ← ROI determinista
        ├── roi_ia/             ← ROI con YOLOv8  (nuevo)
        └── normalizado/
"""

import os
import time
import csv
import cv2
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity as ssim
from skimage.metrics import peak_signal_noise_ratio as psnr
from skimage.metrics import mean_squared_error as mse

# Módulo de detección IA — debe estar en la misma carpeta que este script
from detector_yolo import detectar_fuego_yolo


# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURACIÓN
# ══════════════════════════════════════════════════════════════════════════════

INPUT_DIR  = "C:/Users/marti/Documents/Universidad/TESIS/codigos/banco_baseline_bmp"
OUTPUT_DIR = "C:/Users/marti/Documents/Universidad/TESIS/codigos/resultados_compresion"
CSV_FILE   = "C:/Users/marti/Documents/Universidad/TESIS/codigos/metricas_tesis.csv"

CALIDADES       = [15, 30, 50, 70, 90]
TARGET_SIZES_KB = [10, 30, 55, 100]

# Resolución canónica exigida antes de cualquier compresión (ancho × alto)
TARGET_SIZE = (480, 320)

# Crear subcarpetas de salida (incluyendo la nueva roi_ia)
for sub in ["jpeg", "webp", "roi", "roi_ia", "normalizado"]:
    os.makedirs(os.path.join(OUTPUT_DIR, sub), exist_ok=True)


# ══════════════════════════════════════════════════════════════════════════════
# NORMALIZACIÓN DE RESOLUCIÓN
# ══════════════════════════════════════════════════════════════════════════════

def normalizar_resolucion(ruta_orig: str, target_size: tuple = TARGET_SIZE) -> str:
    """
    Comprueba si la imagen cumple con la resolución objetivo (ancho × alto).
    Si no la cumple, la redimensiona con interpolación LANCZOS4 y guarda una
    copia normalizada en OUTPUT_DIR/normalizado/.

    Retorna la ruta a usar en todo el pipeline posterior.
    """
    img = cv2.imread(ruta_orig)
    if img is None:
        raise FileNotFoundError(f"No se pudo leer: {ruta_orig}")

    alto_actual, ancho_actual = img.shape[:2]
    ancho_obj, alto_obj       = target_size

    if ancho_actual == ancho_obj and alto_actual == alto_obj:
        print(f"  [res] {ancho_actual}×{alto_actual} — ya cumple, sin cambios.")
        return ruta_orig

    print(f"  [res] {ancho_actual}×{alto_actual} → redimensionando a "
          f"{ancho_obj}×{alto_obj} (LANCZOS4)")

    img_norm    = cv2.resize(img, (ancho_obj, alto_obj),
                             interpolation=cv2.INTER_LANCZOS4)
    nombre_norm = os.path.join(OUTPUT_DIR, "normalizado",
                               os.path.basename(ruta_orig))
    cv2.imwrite(nombre_norm, img_norm)
    return nombre_norm


# ══════════════════════════════════════════════════════════════════════════════
# ROI DETERMINISTA — INTERSECCIÓN PJF ∩ RGB ∩ YCbCr
# ══════════════════════════════════════════════════════════════════════════════

def _compute_ycbcr(img_bgr: np.ndarray):
    """BGR → YCbCr. Retorna Y, Cb, Cr como float32."""
    ycrcb     = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2YCrCb)
    Y, Cr, Cb = cv2.split(ycrcb)
    return Y.astype(np.float32), Cb.astype(np.float32), Cr.astype(np.float32)


def _compute_pjf(img_bgr: np.ndarray):
    """
    Espacio PJF desde canales BGR (float32 para evitar overflow).
        P = sqrt(R²+G²+B²)   luminancia vectorial
        J = R − G             cromaticidad rojo-verde
        F = R + G − B         cromaticidad amarillo-azul
    """
    B = img_bgr[:, :, 0].astype(np.float32)
    G = img_bgr[:, :, 1].astype(np.float32)
    R = img_bgr[:, :, 2].astype(np.float32)
    return np.sqrt(R**2 + G**2 + B**2), R - G, R + G - B


def _mask_pjf(P, J, F,
              thresh_P: float = 220.0,
              thresh_J: float = 60.0,
              thresh_F: float = 230.0) -> np.ndarray:
    """(P>thresh_P AND J>thresh_J) OR (F>thresh_F AND J>thresh_J)"""
    mask = np.logical_or(
        np.logical_and(P > thresh_P, J > thresh_J),
        np.logical_and(F > thresh_F, J > thresh_J)
    )
    return mask.astype(np.uint8) * 255


def _mask_rgb(img_bgr: np.ndarray) -> np.ndarray:
    """R > G > B  y  R > R_mean"""
    B, G, R = (img_bgr[:, :, i].astype(np.float32) for i in range(3))
    return ((R > G) & (G > B) & (R > R.mean())).astype(np.uint8) * 255


def _mask_ycbcr(Y, Cb, Cr) -> np.ndarray:
    """Y>=Cb, Y>=Y_mean, Cb<=Cb_mean, Cr>=Cr_mean"""
    mask = (
        (Y  >= Cb)        &
        (Y  >= Y.mean())  &
        (Cb <= Cb.mean()) &
        (Cr >= Cr.mean())
    )
    return mask.astype(np.uint8) * 255


def detectar_fuego_multiespacio(img_bgr: np.ndarray,
                                 min_area: float = 200.0,
                                 dilate_kernel: int = 7,
                                 dilate_iter: int = 3):
    """
    Detector determinista: intersección estricta PJF ∩ RGB ∩ YCbCr.

    Retorna (x, y, w, h) o None.
    min_area=200 px² captura fuegos pequeños (~14×14 px) a 480×320.
    dilate_iter=3 une píxeles dispersos de fuegos con oclusión parcial.
    """
    Y, Cb, Cr = _compute_ycbcr(img_bgr)
    P, J, F   = _compute_pjf(img_bgr)

    m_pjf   = _mask_pjf(P, J, F)
    m_rgb   = _mask_rgb(img_bgr)
    m_ycbcr = _mask_ycbcr(Y, Cb, Cr)

    mask_fused = cv2.bitwise_and(cv2.bitwise_and(m_pjf, m_rgb), m_ycbcr)

    kernel       = cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE, (dilate_kernel, dilate_kernel))
    mask_refined = cv2.dilate(mask_fused, kernel, iterations=dilate_iter)

    contours, _ = cv2.findContours(
        mask_refined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    validos = [c for c in contours if cv2.contourArea(c) >= min_area]

    if not validos:
        return None

    todos = np.vstack(validos)
    return cv2.boundingRect(todos)


# ══════════════════════════════════════════════════════════════════════════════
# MÉTRICAS
# ══════════════════════════════════════════════════════════════════════════════

def calcular_metricas(orig_path: str, comp_path: str) -> dict:
    orig = cv2.imread(orig_path)
    comp = cv2.imread(comp_path)

    if orig.shape != comp.shape:
        comp = cv2.resize(comp, (orig.shape[1], orig.shape[0]))

    return {
        "mse"      : mse(orig, comp),
        "psnr"     : psnr(orig, comp),
        "ssim"     : ssim(orig, comp, channel_axis=2, win_size=3),
        "peso_orig": os.path.getsize(orig_path) / 1024,
        "peso_comp": os.path.getsize(comp_path) / 1024,
    }


def calcular_ssim_roi(orig_path: str, comp_path: str, roi: tuple):
    """SSIM calculado solo dentro de la región ROI detectada."""
    orig_arr = cv2.imread(orig_path)
    comp_arr = cv2.imread(comp_path)
    x, y, w, h = roi
    return ssim(
        orig_arr[y:y+h, x:x+w],
        comp_arr[y:y+h, x:x+w],
        channel_axis=2, win_size=3
    )


# ══════════════════════════════════════════════════════════════════════════════
# LÓGICA DE COMPRESIÓN CON ROI (compartida por ambos métodos)
# ══════════════════════════════════════════════════════════════════════════════

def _aplicar_roi_y_comprimir(img: np.ndarray, roi, out_path: str, q: int):
    """
    Estrategia de compresión con ROI (idéntica para determinista e IA):
        · Si hay ROI: desenfoca el fondo, conserva la zona de fuego nítida.
        · Si no hay ROI: comprime la imagen completa sin modificar.
    Guarda el resultado como WebP con calidad q.
    """
    if roi:
        x, y, w, h      = roi
        fondo            = cv2.GaussianBlur(img, (51, 51), 0)
        fondo[y:y+h, x:x+w] = img[y:y+h, x:x+w]
        img_final        = fondo
    else:
        img_final = img

    Image.fromarray(
        cv2.cvtColor(img_final, cv2.COLOR_BGR2RGB)
    ).save(out_path, "WEBP", quality=q)


# ══════════════════════════════════════════════════════════════════════════════
# COMPRESORES
# ══════════════════════════════════════════════════════════════════════════════

def comprimir_jpeg(in_path: str, out_path: str, q: int) -> None:
    Image.open(in_path).save(out_path, "JPEG", quality=q)


def comprimir_webp(in_path: str, out_path: str, q: int) -> None:
    Image.open(in_path).convert("RGB").save(out_path, "WEBP", quality=q)


def comprimir_roi(in_path: str, out_path: str, q: int):
    """
    WebP con ROI determinista (PJF ∩ RGB ∩ YCbCr).
    Retorna (x, y, w, h) o None.
    """
    img = cv2.imread(in_path)
    roi = detectar_fuego_multiespacio(img)
    _aplicar_roi_y_comprimir(img, roi, out_path, q)
    return roi


def comprimir_roi_ia(in_path: str, out_path: str, q: int):
    """
    WebP con ROI detectada por YOLOv8 (detector neuronal).
    Usa la misma estrategia de compresión que comprimir_roi pero con
    la ROI proveniente de la red neuronal en lugar del detector determinista.
    Retorna (x, y, w, h) o None.
    """
    img = cv2.imread(in_path)
    roi = detectar_fuego_yolo(img)
    _aplicar_roi_y_comprimir(img, roi, out_path, q)
    return roi


# ══════════════════════════════════════════════════════════════════════════════
# BÚSQUEDA POR BITRATE OBJETIVO
# ══════════════════════════════════════════════════════════════════════════════

def buscar_calidad_por_tamano(func, in_path: str, temp_path: str,
                               target_kb: float) -> int:
    """
    Itera calidades de 5 en 5 buscando la que produce el tamaño
    más cercano al objetivo en KB.
    """
    mejor_q    = 5
    mejor_diff = float("inf")

    for q in range(5, 96, 5):
        func(in_path, temp_path, q)
        size = os.path.getsize(temp_path) / 1024
        diff = abs(size - target_kb)

        if diff < mejor_diff:
            mejor_diff = diff
            mejor_q    = q

    return mejor_q


# ══════════════════════════════════════════════════════════════════════════════
# PIPELINE PRINCIPAL
# ══════════════════════════════════════════════════════════════════════════════

def procesar():
    archivos = [f for f in os.listdir(INPUT_DIR) if f.endswith(".jpeg")]

    with open(CSV_FILE, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Archivo", "Metodo", "Modo", "Calidad", "TargetKB",
            "PesoOrig", "PesoComp", "CR", "Ahorro",
            "MSE", "PSNR", "SSIM", "SSIM_ROI", "Tiempo"
        ])

        for archivo in archivos:
            ruta = os.path.join(INPUT_DIR, archivo)
            print(f"\n{'─'*60}")
            print(f"Procesando: {archivo}")

            # ── Normalización de resolución (480×320) ─────────────────────
            ruta = normalizar_resolucion(ruta)

            # ── Tabla de métodos ──────────────────────────────────────────
            # Tupla: (nombre_csv, función, extensión, es_roi)
            # es_roi=True → se calcula SSIM_ROI sobre la zona detectada
            metodos = [
                ("JPEG",   comprimir_jpeg,   ".jpg",  False),
                ("WEBP",   comprimir_webp,   ".webp", False),
                ("ROI",    comprimir_roi,    ".webp", True),
                ("ROI_IA", comprimir_roi_ia, ".webp", True),
            ]

            # ── Modo 1: calidad fija ──────────────────────────────────────
            for q in CALIDADES:
                for metodo, func, ext, es_roi in metodos:

                    out = os.path.join(
                        OUTPUT_DIR, metodo.lower(),
                        f"{archivo}_{q}{ext}"
                    )

                    t0  = time.time()
                    roi = func(ruta, out, q)
                    t   = time.time() - t0

                    if not es_roi:
                        roi = None

                    m      = calcular_metricas(ruta, out)
                    cr     = m["peso_orig"] / m["peso_comp"]
                    ahorro = (1 - m["peso_comp"] / m["peso_orig"]) * 100

                    ssim_roi = None
                    if es_roi and roi:
                        ssim_roi = calcular_ssim_roi(ruta, out, roi)

                    writer.writerow([
                        archivo, metodo, "QUALITY", q, None,
                        m["peso_orig"], m["peso_comp"], cr, ahorro,
                        m["mse"], m["psnr"], m["ssim"], ssim_roi, t
                    ])

                    tag = f"ROI={roi}" if es_roi else ""
                    print(f"  {metodo:<7} q={q:2d}  "
                          f"PSNR={m['psnr']:6.2f}  SSIM={m['ssim']:.4f}  "
                          f"CR={cr:.2f}x  {tag}")

            # ── Modo 2: bitrate fijo ──────────────────────────────────────
            for target in TARGET_SIZES_KB:
                for metodo, func, ext, es_roi in metodos:

                    temp = "temp_bitrate.webp"
                    q    = buscar_calidad_por_tamano(func, ruta, temp, target)

                    out = os.path.join(
                        OUTPUT_DIR, metodo.lower(),
                        f"{archivo}_target{target}{ext}"
                    )

                    t0  = time.time()
                    roi = func(ruta, out, q)
                    t   = time.time() - t0

                    if not es_roi:
                        roi = None

                    m      = calcular_metricas(ruta, out)
                    cr     = m["peso_orig"] / m["peso_comp"]
                    ahorro = (1 - m["peso_comp"] / m["peso_orig"]) * 100

                    ssim_roi = None
                    if es_roi and roi:
                        ssim_roi = calcular_ssim_roi(ruta, out, roi)

                    writer.writerow([
                        archivo, metodo, "BITRATE", q, target,
                        m["peso_orig"], m["peso_comp"], cr, ahorro,
                        m["mse"], m["psnr"], m["ssim"], ssim_roi, t
                    ])

                    tag = f"ROI={roi}" if es_roi else ""
                    print(f"  {metodo:<7} target={target:3d}KB  q={q:2d}  "
                          f"PSNR={m['psnr']:6.2f}  SSIM={m['ssim']:.4f}  "
                          f"CR={cr:.2f}x  {tag}")

    print(f"\n{'═'*60}")
    print("✅ Experimento completo →", CSV_FILE)


if __name__ == "__main__":
    procesar()