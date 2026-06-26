"""
consolidar_resultados.py   (corre en la PC)
══════════════════════════════════════════════════════════════════════════════
Consolida los CSV de RECEPTOR (rx_campania_*.csv) de TODAS las carpetas de
resultados de la campaña de Fase 2 en un único dataset maestro.

PROBLEMA QUE RESUELVE
─────────────────────
Cada rx_campania_*.csv solo distingue Modo_Distancia (corta/media) y Protocolo
(MPLR/ARQ). Los demás factores experimentales —distancia física (260 m vs
2,5 km), método de compresión (jpeg/webp/roiHSV/roiIA) y antena (max/media/min)—
están codificados ÚNICAMENTE en el nombre de la carpeta. Este script los parsea
y los inyecta como columnas, de modo que el dataset maestro sea autosuficiente
para cualquier análisis/gráfico posterior.

SOLO LADO RX (por ahora)
────────────────────────
Las métricas exclusivas del transmisor (Retransmisiones_Total, Throughput_Bps,
Rondas_TX, BVACK…) viven en los tx_*.csv que quedaron en la Raspberry Pi.
Cuando se recuperen, se podrán unir al maestro por la CLAVE DE UNIÓN:

    (Distancia, Modo_Distancia, Metodo, Antena, Protocolo, Iteracion)

Esa clave identifica unívocamente cada ráfaga. (Ver merge_tx() más abajo, dejado
preparado como gancho para el futuro.)

SALIDA
──────
  dataset_maestro.csv  — una fila por ráfaga recibida, con las columnas de factor
                         antepuestas a todas las columnas originales del RX.

Uso:
    python consolidar_resultados.py
        [--base .]                 # dir donde están las carpetas resultados_*
        [--out dataset_maestro.csv]
        [--patron "resultados_*"]
"""

import os
import re
import sys
import csv
import glob
import argparse

# Consola de Windows (cp1252) no puede imprimir los caracteres de caja/σ.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ── Columnas originales del rx_campania (orden canónico del maestro_receptor) ──
RX_FIELDS = [
    "Timestamp", "Modo_Distancia", "Protocolo", "Iteracion", "img_id",
    "SF", "BW_kHz", "Freq_MHz", "MTU_canal_B", "Payload_Total_B",
    "Fragmentos_Esperados", "Fragmentos_Recibidos", "Fragmentos_RX_Total",
    "Duplicados", "PDR_pct", "Latencia_Total_s", "ToA_ms_frag", "Overhead_pct",
    "RSSI_avg_dBm", "RSSI_min_dBm", "RSSI_max_dBm", "RSSI_std_dB",
    "SNR_avg_dB", "SNR_min_dB", "SNR_max_dB", "SNR_std_dB",
]

# ── Columnas de factor que añadimos (parseadas del nombre de carpeta) ─────────
FACTOR_FIELDS = [
    "Distancia",        # 260m | 2.5km
    "Metodo",           # jpeg | webp | roiHSV | roiIA
    "Antena",           # max | media | min
    "Imagen",           # AL_im1 (por ahora todo AL1)
    "Modo_Carpeta",     # modo inferido del nombre (corta si _modocorta, si no media)
    "Carpeta_Origen",   # nombre de la carpeta, para trazabilidad
]

OUT_FIELDS = FACTOR_FIELDS + RX_FIELDS


# ── Parseo de factores desde el nombre de la carpeta ──────────────────────────
def parse_metodo(nombre: str) -> str:
    n = nombre.lower()
    # roiHSV / roiIA antes que genéricos; jpeg/webp directos
    if "roihsv" in n:
        return "roiHSV"
    if "roiia" in n:
        return "roiIA"
    if "jpeg" in n or "jpg" in n:
        return "jpeg"
    if "webp" in n:
        return "webp"
    return "desconocido"


def parse_distancia(nombre: str) -> str:
    return "2.5km" if "2km" in nombre.lower() else "260m"


def parse_antena(nombre: str) -> str:
    n = nombre.lower()
    if "antena3" in n:
        return "min"      # antena de menor ganancia (~2 dBi)
    if "antena2" in n:
        return "media"    # antena de ganancia media (~5 dBi)
    return "max"          # por defecto: antena de máxima ganancia (~8 dBi)


def parse_modo_carpeta(nombre: str) -> str:
    return "corta" if "modocorta" in nombre.lower() else "media"


def parse_imagen(nombre: str) -> str:
    m = re.search(r'(AL|BL|CI)(\d)', nombre, re.IGNORECASE)
    if m:
        return f"{m.group(1).upper()}_im{m.group(2)}"
    return "desconocida"


def factores_de_carpeta(nombre: str) -> dict:
    return {
        "Distancia":      parse_distancia(nombre),
        "Metodo":         parse_metodo(nombre),
        "Antena":         parse_antena(nombre),
        "Imagen":         parse_imagen(nombre),
        "Modo_Carpeta":   parse_modo_carpeta(nombre),
        "Carpeta_Origen": nombre,
    }


# ── Gancho para el futuro: unión con los tx_*.csv (cuando se recuperen) ────────
def clave_union(row: dict) -> tuple:
    """Clave que identifica unívocamente una ráfaga, compartida entre RX y TX.
    Cuando existan los tx_*.csv, hacer merge sobre esta tupla."""
    return (row["Distancia"], row["Modo_Distancia"], row["Metodo"],
            row["Antena"], row["Protocolo"], row["Iteracion"])


# ── Consolidación principal ───────────────────────────────────────────────────
def consolidar(base_dir: str, patron: str, out_path: str) -> None:
    carpetas = sorted(d for d in glob.glob(os.path.join(base_dir, patron))
                      if os.path.isdir(d))
    if not carpetas:
        raise SystemExit(f"No se encontraron carpetas con patrón '{patron}' en {base_dir}")

    filas = []
    resumen = []   # (carpeta, n_filas, advertencias)

    for carpeta in carpetas:
        nombre = os.path.basename(carpeta)
        rx_csvs = glob.glob(os.path.join(carpeta, "rx_*.csv"))
        if not rx_csvs:
            resumen.append((nombre, 0, "SIN rx_*.csv — OMITIDA"))
            continue
        if len(rx_csvs) > 1:
            resumen.append((nombre, 0, f"⚠ {len(rx_csvs)} rx_*.csv — uso el primero"))
        rx_csv = sorted(rx_csvs)[0]

        factores = factores_de_carpeta(nombre)
        n_filas_carpeta = 0
        mismatch = 0

        with open(rx_csv, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for r in reader:
                fila = dict(factores)
                fila.update({k: r.get(k, "") for k in RX_FIELDS})
                # Validación cruzada: modo del nombre vs modo registrado en el CSV
                if fila["Modo_Carpeta"] != fila["Modo_Distancia"]:
                    mismatch += 1
                filas.append(fila)
                n_filas_carpeta += 1

        adv = ""
        if mismatch:
            adv = (f"⚠ {mismatch} filas con Modo_Carpeta≠Modo_Distancia "
                   f"({factores['Modo_Carpeta']} vs CSV)")
        if factores["Metodo"] == "desconocido":
            adv += "  ⚠ método no reconocido"
        resumen.append((nombre, n_filas_carpeta, adv))

    # Escribir dataset maestro
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=OUT_FIELDS)
        writer.writeheader()
        writer.writerows(filas)

    # ── Reporte en consola ────────────────────────────────────────────────────
    print("═" * 78)
    print("  CONSOLIDACIÓN FASE 2 — solo lado RX")
    print("═" * 78)
    for nombre, n, adv in resumen:
        marca = f"[{n:3d}]"
        print(f"  {marca} {nombre}")
        for fac in ("Distancia", "Metodo", "Antena", "Modo_Carpeta"):
            pass
        d = factores_de_carpeta(nombre)
        print(f"        → dist={d['Distancia']:6s} metodo={d['Metodo']:8s} "
              f"antena={d['Antena']:5s} modo={d['Modo_Carpeta']}")
        if adv:
            print(f"        {adv}")
    print("─" * 78)
    print(f"  Carpetas procesadas : {sum(1 for _,n,_ in resumen if n>0)}")
    print(f"  Filas totales       : {len(filas)}")
    print(f"  Dataset maestro     : {out_path}")
    print("═" * 78)

    # Conteo rápido por celda experimental (útil para verificar densidad)
    from collections import Counter
    celdas = Counter((r["Distancia"], r["Modo_Distancia"], r["Metodo"],
                      r["Antena"], r["Protocolo"]) for r in filas)
    print("\n  Densidad por celda (Distancia, Modo, Metodo, Antena, Protocolo):")
    for celda, n in sorted(celdas.items()):
        print(f"    {n:3d}  {celda}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Consolida los rx_campania de Fase 2")
    p.add_argument("--base", default=".", help="Dir con las carpetas resultados_*")
    p.add_argument("--out", default="dataset_maestro.csv", help="CSV de salida")
    p.add_argument("--patron", default="resultados_*", help="Glob de carpetas")
    args = p.parse_args()
    consolidar(args.base, args.patron, args.out)
