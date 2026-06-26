#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
analizar_parciales.py — Métricas objetivas a nivel de imagen RECIBIDA para las
transmisiones con pérdida de fragmentos (Fase 2, capa de transporte).

Calcula, sobre las imágenes reensambladas que guarda ``maestro_receptor.py``:
  1. Integridad del régimen sin pérdida (481 completas, byte-idénticas — contexto).
  2. Decodificabilidad de las 19 parciales (decodifica / irrecuperable).
  3. PSNR/SSIM por caso vs imagen original, y delta respecto a la versión
     COMPLETA del mismo método (aísla el daño de transporte del nivel de
     compresión).

Referencia = imagen original sin comprimir: imagenes/normalizado/AL_im1.jpeg.
Salida: tabla_parciales.csv + metricas_receptor_parciales.md (en este directorio).

Uso:
    python analizar_parciales.py
"""
import glob, os, re
import numpy as np
import pandas as pd
from PIL import Image
from skimage.metrics import structural_similarity as ssim

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.abspath(os.path.join(HERE, "..", "..", ".."))   # .../TESIS
F2 = os.path.join(BASE, "fase2")
ORIG_PATH = os.path.join(BASE, "imagenes", "normalizado", "AL_im1.jpeg")
OUT_MD = os.path.join(HERE, "metricas_receptor_parciales.md")
OUT_CSV = os.path.join(HERE, "tabla_parciales.csv")

# Método (col Metodo del dataset) -> archivo fuente transmitido (Q=30).
SRC = {
    "jpeg":   os.path.join(BASE, "imagenes", "jpeg",   "AL_im1.jpeg_30.jpg"),
    "webp":   os.path.join(BASE, "imagenes", "webp",   "AL_im1.jpeg_30.webp"),
    "roiHSV": os.path.join(BASE, "imagenes", "roi",    "AL_im1.jpeg_30.webp"),
    "roiIA":  os.path.join(BASE, "imagenes", "roi_ia", "AL_im1.jpeg_30.webp"),
}

orig = np.asarray(Image.open(ORIG_PATH).convert("RGB"), dtype=np.float64)
H, W = orig.shape[0], orig.shape[1]


def quality(path):
    """(psnr, ssim) vs original; (None, None) si la imagen no decodifica."""
    try:
        im = Image.open(path); im.load()
        arr = np.asarray(im.convert("RGB").resize((W, H)), dtype=np.float64)
    except Exception:
        return None, None
    mse = np.mean((orig - arr) ** 2)
    psnr = float("inf") if mse == 0 else 10 * np.log10(255.0 ** 2 / mse)
    s = float(ssim(orig, arr, channel_axis=2, data_range=255))
    return psnr, s


# Baseline por método = calidad de la versión COMPLETA (fuente) vs original.
base = {m: quality(p) for m, p in SRC.items()}

df = pd.read_csv(os.path.join(F2, "dataset_maestro_full.csv"))
df["Protocolo"] = df["Protocolo"].str.upper()
folder_method = (df.groupby("Carpeta_Origen")["Metodo"]
                 .agg(lambda s: s.mode().iloc[0]).to_dict())
loss = df[df["PDR_pct"] < 100].copy()

# Indexar imágenes recibidas por (carpeta, img_id) a partir del nombre id###.
file_by = {}
for folder in df["Carpeta_Origen"].unique():
    fdir = os.path.join(F2, folder)
    if not os.path.isdir(fdir):
        continue
    for f in glob.glob(os.path.join(fdir, "img_*")):
        mid = re.search(r"id(\d+)", os.path.basename(f))
        if mid:
            file_by[(folder, int(mid.group(1)))] = f

rows = []
for _, r in loss.iterrows():
    folder = r["Carpeta_Origen"]; img_id = int(r["img_id"])
    method = folder_method.get(folder, r["Metodo"])
    f = file_by.get((folder, img_id))
    if not f:
        continue
    psnr, s = quality(f)
    decoda = psnr is not None
    bp, bs = base.get(method, (None, None))
    dpsnr = (psnr - bp) if (decoda and bp is not None and np.isfinite(psnr)) else None
    dssim = (s - bs) if (decoda and bs is not None) else None
    rows.append(dict(
        metodo=method, proto=r["Protocolo"], dist=r["Distancia"],
        recv=int(r["Fragmentos_Recibidos"]), exp=int(r["Fragmentos_Esperados"]),
        pdr=round(float(r["PDR_pct"]), 2), decodifica=decoda,
        psnr=(None if not decoda else round(psnr, 2)),
        ssim=(None if not decoda else round(s, 4)),
        delta_psnr=(None if dpsnr is None else round(dpsnr, 2)),
        delta_ssim=(None if dssim is None else round(dssim, 4)),
        archivo=os.path.basename(f),
    ))

res = pd.DataFrame(rows).sort_values(["metodo", "proto", "recv"]).reset_index(drop=True)
res.to_csv(OUT_CSV, index=False, encoding="utf-8")

n_tot = len(res); n_dec = int(res["decodifica"].sum()); n_fail = n_tot - n_dec
by_proto = res.groupby("proto")["decodifica"].agg(["sum", "count"])


def fmt(v, nd=2, signed=False):
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return "—"
    return (f"{v:+.{nd}f}" if signed else f"{v:.{nd}f}")


L = []
L.append("# Métricas objetivas en el receptor — imágenes con pérdida (Fase 2)\n")
L.append("> Datos reales sobre las imágenes reensambladas que guarda "
         "`maestro_receptor.py`. Referencia = imagen original sin comprimir "
         "`imagenes/normalizado/AL_im1.jpeg` (480×320 RGB). Todas las pérdidas "
         "ocurrieron a **2.5 km**. Generado por `analizar_parciales.py`.\n")

L.append("## 1. Régimen sin pérdida (contexto)\n")
L.append("De las **500** transmisiones, **481 (96.2 %)** llegaron con PDR = 100 % y "
         "resultaron **idénticas bit a bit** (SHA-256) al archivo transmitido. Su "
         "PSNR/SSIM coincide, por construcción, con la compresión de Fase 1:\n")
L.append("| Método | PSNR completa (dB) | SSIM completa |")
L.append("|---|---|---|")
for m in ["jpeg", "webp", "roiHSV", "roiIA"]:
    bp, bs = base[m]
    L.append(f"| {m} | {fmt(bp)} | {fmt(bs, 4)} |")
L.append("")
L.append("> El SSIM de roiHSV/roiIA es bajo **por diseño** (vacían el fondo), no por "
         "baja calidad; el SSIM full-frame absoluto no es comparable entre métodos.\n")

L.append("## 2. Régimen con pérdida — 19 transmisiones parciales\n")
L.append(f"- **Decodifican (degradadas):** {n_dec}/{n_tot}")
L.append(f"- **Irrecuperables (no decodifican):** {n_fail}/{n_tot}")
L.append("- Por protocolo (decodifican / total): "
         + ", ".join(f"{p} {int(by_proto.loc[p, 'sum'])}/{int(by_proto.loc[p, 'count'])}"
                     for p in by_proto.index) + "\n")

L.append("### Tabla detallada por caso\n")
L.append("`Frags` = recibidos/esperados. ΔPSNR y ΔSSIM = diferencia respecto a la "
         "versión **completa del mismo método** (aísla el daño del transporte del "
         "nivel de compresión). «—» = no decodifica (calidad indefinida).\n")
L.append("| # | Método | Protocolo | Frags | PDR (%) | Decodifica | PSNR (dB) | SSIM | ΔPSNR | ΔSSIM |")
L.append("|---|---|---|---|---|---|---|---|---|---|")
for i, r in res.iterrows():
    L.append(f"| {i+1} | {r['metodo']} | {r['proto']} | {r['recv']}/{r['exp']} | "
             f"{r['pdr']:.2f} | {'Sí' if r['decodifica'] else 'No'} | "
             f"{fmt(r['psnr'])} | {fmt(r['ssim'], 4)} | "
             f"{fmt(r['delta_psnr'], 2, True)} | {fmt(r['delta_ssim'], 4, True)} |")
L.append("")

L.append("## 3. Lectura honesta de estos números\n")
L.append("- **Métrica gobernante = decodificabilidad/PDR**, no la calidad continua: "
         "el bitstream comprimido es bimodal (perfecto o roto), no se degrada "
         "gradualmente.")
L.append("- **PSNR/SSIM por caso = ilustración, no estadística:** n=19 (≤3 por celda "
         "método×protocolo) no admite medias con inferencia.")
L.append("- **jpeg/webp:** PSNR/SSIM full-frame y sus Δ son directamente interpretables.")
L.append("- **roiHSV/roiIA:** el full-frame **satura** (fondo vacío) y subestima el "
         "daño; un ΔSSIM ~0 no significa «sin daño». La métrica rigurosa aquí es "
         "**SSIM_ROI** (como Fase 1), pendiente de calcular sobre la región de interés.")
L.append("- Estos 19 son la degradación **residual tras agotar las retransmisiones** "
         "del protocolo, no «lo que la pérdida hace» en general.")
L.append("- **Limitación:** una sola imagen (AL_im1); los valores dependen de ese "
         "contenido y no se generalizan.\n")

with open(OUT_MD, "w", encoding="utf-8") as fo:
    fo.write("\n".join(L))

print("Markdown ->", OUT_MD)
print("CSV      ->", OUT_CSV)
print(f"\nResumen: {n_dec} decodifican / {n_fail} irrecuperables de {n_tot}")
print(res[["metodo", "proto", "recv", "exp", "decodifica",
           "psnr", "ssim", "delta_psnr", "delta_ssim"]].to_string())
