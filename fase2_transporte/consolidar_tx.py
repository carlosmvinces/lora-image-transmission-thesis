"""
consolidar_tx.py   (corre en la PC)
══════════════════════════════════════════════════════════════════════════════
Une las métricas del TRANSMISOR (tx_*.csv, recuperadas de la Raspberry Pi y
guardadas en tx/<carpeta descriptiva>/) sobre el dataset maestro del RECEPTOR
(dataset_maestro.csv, producido por consolidar_resultados.py).

Materializa el "gancho" merge_tx() que dejó preparado consolidar_resultados.py.

CLAVE DE UNIÓN (una ráfaga es única bajo):
    (Distancia, Modo_Distancia, Metodo, Antena, Protocolo, Iteracion)

MAPEO carpeta TX → factores
───────────────────────────
Los nombres de las carpetas en tx/ son autoexplicativos:
    "2km …"            → Distancia 2.5km   ;  "base …"  → Distancia 260m
    "… modo corta/media" → Modo_Distancia
    "jpeg/webp/roi hsv/roi ia" → Metodo
    "antena2" → Antena media (~5 dBi) ; "antena3" → Antena min (~2 dBi)
    (sin token de antena) → Antena max (~8 dBi)

CASO ESPECIAL — carpetas de benchmark de antena:
    "base antena antena2/antena3 modo media" NO llevan el método en el nombre.
    Se confirma que son roiHSV por TRES vías independientes:
      (1) columna Archivo = "AL_im1.jpeg_30.webp" (salida de ROI-HSV Q=30),
      (2) N_Fragmentos = 18 (idéntico a las celdas roiHSV),
      (3) correspondencia 1:1 con las únicas celdas RX sin TX
          (260m, media, roiHSV, media) y (260m, media, roiHSV, min).
    No es una suposición: el método se deriva del contenido del propio CSV.

SALIDA
──────
  dataset_maestro_full.csv — el maestro RX con las columnas TX_* añadidas.
"""

import os
import re
import sys
import csv
import glob
import argparse
from collections import Counter

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ── Columnas del tx_campania que inyectamos (con prefijo TX_ para trazabilidad) ─
# Se excluyen las que ya están en el RX o son la propia clave de unión
# (Modo_Distancia, Protocolo, Iteracion). El resto de columnas TX son métricas
# exclusivas del transmisor.
TX_COLS = [
    "Timestamp", "Indice_Global", "img_id", "Archivo",
    "Peso_Comprimido_B", "N_Fragmentos", "MTU_B", "Payload_Neto_B",
    "SF", "BW_kHz", "Freq_MHz", "TX_Power_dBm",
    "ToA_Teorico_ms_frag", "Tiempo_Burst_s", "Throughput_Bps",
    "Retransmisiones_Total", "Frags_Skipped", "Rondas_TX", "PDR_TX_pct",
    "BVACK_Recibido", "N_Faltantes_BVACK", "Faltantes_BVACK",
]
TX_OUT = ["TX_" + c for c in TX_COLS]


# ── Parseo de factores desde el nombre de la carpeta TX ───────────────────────
def parse_metodo(nombre: str, archivo: str = "") -> str:
    n = nombre.lower()
    if "roi hsv" in n or "roihsv" in n:
        return "roiHSV"
    if "roi ia" in n or "roiia" in n:
        return "roiIA"
    if "jpeg" in n or "jpg" in n:
        return "jpeg"
    if "webp" in n:
        return "webp"
    # Carpetas de antena: el método no está en el nombre; se infiere del Archivo.
    a = archivo.lower()
    if a.endswith("_30.webp"):       # salida de ROI-HSV Q=30
        return "roiHSV"
    return "desconocido"


def parse_distancia(nombre: str) -> str:
    return "2.5km" if "2km" in nombre.lower() else "260m"


def parse_antena(nombre: str) -> str:
    n = nombre.lower()
    if "antena3" in n:
        return "min"
    if "antena2" in n:
        return "media"
    return "max"


def parse_modo(nombre: str) -> str:
    return "corta" if "corta" in nombre.lower() else "media"


def clave(distancia, modo, metodo, antena, protocolo, iteracion) -> tuple:
    return (distancia, modo, metodo, antena, protocolo, str(iteracion))


# ── Carga del índice TX: clave_union → fila TX ────────────────────────────────
def cargar_tx(tx_dir: str):
    indice = {}
    colisiones = 0
    carpetas = sorted(d for d in glob.glob(os.path.join(tx_dir, "*"))
                      if os.path.isdir(d))
    resumen = []
    for carpeta in carpetas:
        nombre = os.path.basename(carpeta)
        n = 0
        for c in sorted(glob.glob(os.path.join(carpeta, "*.csv"))):
            with open(c, newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    metodo = parse_metodo(nombre, r.get("Archivo", ""))
                    k = clave(parse_distancia(nombre), parse_modo(nombre),
                              metodo, parse_antena(nombre),
                              r["Protocolo"], r["Iteracion"])
                    if k in indice:
                        colisiones += 1
                    indice[k] = r
                    n += 1
        resumen.append((nombre, n, parse_distancia(nombre), parse_modo(nombre),
                        parse_metodo(nombre, "AL_im1.jpeg_30.webp"
                                     if "antena" in nombre.lower() else ""),
                        parse_antena(nombre)))
    return indice, colisiones, resumen


# ── Merge principal ───────────────────────────────────────────────────────────
def merge(rx_path: str, tx_dir: str, out_path: str) -> None:
    with open(rx_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rx_fields = reader.fieldnames
        rx_rows = list(reader)

    tx_idx, colisiones, resumen = cargar_tx(tx_dir)

    out_fields = rx_fields + TX_OUT
    emparejadas = 0
    sin_tx = []

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=out_fields)
        w.writeheader()
        for r in rx_rows:
            k = clave(r["Distancia"], r["Modo_Distancia"], r["Metodo"],
                      r["Antena"], r["Protocolo"], r["Iteracion"])
            tx = tx_idx.get(k)
            fila = dict(r)
            if tx is not None:
                for c, oc in zip(TX_COLS, TX_OUT):
                    fila[oc] = tx.get(c, "")
                emparejadas += 1
            else:
                for oc in TX_OUT:
                    fila[oc] = ""
                sin_tx.append(k)
            w.writerow(fila)

    # ── Reporte ────────────────────────────────────────────────────────────────
    print("═" * 78)
    print("  UNIÓN FASE 2 — RX  ⨝  TX")
    print("═" * 78)
    for nombre, n, dist, modo, met, ant in resumen:
        print(f"  [{n:3d}] {nombre}")
        print(f"        → dist={dist:6s} metodo={met:8s} antena={ant:5s} modo={modo}")
    print("─" * 78)
    print(f"  Filas RX               : {len(rx_rows)}")
    print(f"  Filas TX (índice)      : {len(tx_idx)}")
    print(f"  Filas RX con TX         : {emparejadas}")
    print(f"  Filas RX SIN TX         : {len(sin_tx)}")
    print(f"  Colisiones de clave TX  : {colisiones}")
    if sin_tx:
        print("  ⚠ Claves RX sin pareja TX:")
        for k in sin_tx[:20]:
            print("     ", k)
    print(f"  Dataset maestro completo: {out_path}")
    print("═" * 78)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Une los tx_*.csv sobre dataset_maestro.csv")
    p.add_argument("--rx", default="dataset_maestro.csv")
    p.add_argument("--tx-dir", default="tx")
    p.add_argument("--out", default="dataset_maestro_full.csv")
    args = p.parse_args()
    merge(args.rx, args.tx_dir, args.out)
