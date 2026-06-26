"""
Análisis MOS (Mean Opinion Score) - Evaluación Subjetiva ITU-T P.910
Tesis: Evaluación de transmisión de imágenes LoRa para monitorización de emergencias
"""

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import seaborn as sns
from pathlib import Path

# ─────────────────────────────────────────────────────────────────────────────
# MAPEO: índice del formulario (1-48) → (Escenario, Método, Q)
# Derivado de leyenda_muestras.csv: columna "En el forms" indica el número de
# muestra en el formulario Google Forms.
# ─────────────────────────────────────────────────────────────────────────────
FORMS_MAP = {
    # ── Alta Luminancia (AL_im1) ──
     1: ("Alta Luminancia", "JPEG",          15),
     2: ("Alta Luminancia", "JPEG",          30),
     3: ("Alta Luminancia", "JPEG",          50),
     4: ("Alta Luminancia", "JPEG",          70),
     5: ("Alta Luminancia", "WebP",          15),
     6: ("Alta Luminancia", "WebP",          30),
     7: ("Alta Luminancia", "WebP",          50),
     8: ("Alta Luminancia", "WebP",          70),
     9: ("Alta Luminancia", "ROI Colores",   15),
    10: ("Alta Luminancia", "ROI Colores",   30),
    11: ("Alta Luminancia", "ROI Colores",   50),
    12: ("Alta Luminancia", "ROI Colores",   70),
    13: ("Alta Luminancia", "ROI IA (YOLO)", 15),
    14: ("Alta Luminancia", "ROI IA (YOLO)", 30),
    15: ("Alta Luminancia", "ROI IA (YOLO)", 50),
    16: ("Alta Luminancia", "ROI IA (YOLO)", 70),
    # ── Baja Luminancia (BL_im1) ──
    17: ("Baja Luminancia",  "JPEG",          15),
    18: ("Baja Luminancia",  "JPEG",          30),
    19: ("Baja Luminancia",  "JPEG",          50),
    20: ("Baja Luminancia",  "JPEG",          70),
    21: ("Baja Luminancia",  "WebP",          15),
    22: ("Baja Luminancia",  "WebP",          30),
    23: ("Baja Luminancia",  "WebP",          50),
    24: ("Baja Luminancia",  "WebP",          70),
    25: ("Baja Luminancia",  "ROI Colores",   15),
    26: ("Baja Luminancia",  "ROI Colores",   30),
    27: ("Baja Luminancia",  "ROI Colores",   50),
    28: ("Baja Luminancia",  "ROI Colores",   70),
    29: ("Baja Luminancia",  "ROI IA (YOLO)", 15),
    30: ("Baja Luminancia",  "ROI IA (YOLO)", 30),
    31: ("Baja Luminancia",  "ROI IA (YOLO)", 50),
    32: ("Baja Luminancia",  "ROI IA (YOLO)", 70),
    # ── Con Interferentes (CI_im2) ──
    33: ("Con Interferentes", "JPEG",          15),
    34: ("Con Interferentes", "JPEG",          30),
    35: ("Con Interferentes", "JPEG",          50),
    36: ("Con Interferentes", "JPEG",          70),
    37: ("Con Interferentes", "WebP",          15),
    38: ("Con Interferentes", "WebP",          30),
    39: ("Con Interferentes", "WebP",          50),
    40: ("Con Interferentes", "WebP",          70),
    41: ("Con Interferentes", "ROI Colores",   15),
    42: ("Con Interferentes", "ROI Colores",   30),
    43: ("Con Interferentes", "ROI Colores",   50),
    44: ("Con Interferentes", "ROI Colores",   70),
    45: ("Con Interferentes", "ROI IA (YOLO)", 15),
    46: ("Con Interferentes", "ROI IA (YOLO)", 30),
    47: ("Con Interferentes", "ROI IA (YOLO)", 50),
    48: ("Con Interferentes", "ROI IA (YOLO)", 70),
}

# ─────────────────────────────────────────────────────────────────────────────
# FASE 1 – Carga, limpieza y cálculo de MOS
# ─────────────────────────────────────────────────────────────────────────────

CSV_PATH = Path(__file__).parent / (
    "Evaluación subjetiva de calidad de imagen "
    "(monitorización de eventos de emergencia) (respuestas) "
    "- Respuestas de formulario 1.csv"
)

df_raw = pd.read_csv(CSV_PATH)

# ── Extraer y normalizar columnas de respuestas ──────────────────────────────
# Cada par de columnas tiene la forma:
#   "Muestra N [1. Calidad Visual General de toda la imagen]"
#   "Muestra N [2. Claridad del incendio o humo]"
# Los valores son cadenas como "4 - Bueno"; extraemos solo el número.

def extract_score(val):
    """Convierte '4 - Bueno' → 4; NaN → NaN."""
    if pd.isna(val):
        return np.nan
    return int(str(val).split(" - ")[0].strip())

records = []
for idx, row in df_raw.iterrows():
    scores_p1 = []
    scores_p2 = []
    for n in range(1, 49):
        col_p1 = f"Muestra {n} [1. Calidad Visual General de toda la imagen]"
        col_p2 = f"Muestra {n} [2. Claridad del incendio o humo]"
        scores_p1.append(extract_score(row.get(col_p1)))
        scores_p2.append(extract_score(row.get(col_p2)))
    records.append({
        "respondent": idx,
        "scores_p1": scores_p1,   # lista de 48 valores (1-5 o NaN)
        "scores_p2": scores_p2,
    })

df_scores = pd.DataFrame(records)

# ── Filtrar respondentes "perezosos" ─────────────────────────────────────────
# Criterio: respondió ÚNICAMENTE 1 o ÚNICAMENTE 5 en todas sus respuestas.
def is_lazy(row):
    all_vals = [v for v in row["scores_p1"] + row["scores_p2"] if not np.isnan(v)]
    if len(all_vals) == 0:
        return True
    unique = set(all_vals)
    return unique == {1} or unique == {5}

lazy_mask = df_scores.apply(is_lazy, axis=1)
n_lazy = lazy_mask.sum()
print(f"Respondentes eliminados (perezosos): {n_lazy} / {len(df_scores)}")
df_clean = df_scores[~lazy_mask].copy()
print(f"Respondentes válidos: {len(df_clean)}")

# ── Construir tabla larga (tidy) ──────────────────────────────────────────────
rows_tidy = []
for _, row in df_clean.iterrows():
    for n in range(1, 49):
        escenario, metodo, q = FORMS_MAP[n]
        rows_tidy.append({
            "respondent":    row["respondent"],
            "Escenario":     escenario,
            "Metodo":        metodo,
            "Q":             q,
            "P1_Calidad":    row["scores_p1"][n - 1],
            "P2_Inteligibilidad": row["scores_p2"][n - 1],
        })

df_tidy = pd.DataFrame(rows_tidy)

# ── Calcular MOS agrupando por Escenario × Método × Q ────────────────────────
df_mos = (
    df_tidy
    .groupby(["Escenario", "Metodo", "Q"], as_index=False)
    .agg(
        MOS_P1=("P1_Calidad",        "mean"),
        MOS_P2=("P2_Inteligibilidad", "mean"),
        N_resp=("P1_Calidad",         "count"),
    )
)

print("\n── DataFrame MOS maestro (primeras filas) ──")
print(df_mos.head(12).to_string(index=False))

# ─────────────────────────────────────────────────────────────────────────────
# Estilo académico global
# ─────────────────────────────────────────────────────────────────────────────
plt.rcParams.update({
    "font.family":  "serif",
    "axes.grid":    True,
    "grid.alpha":   0.4,
    "axes.spines.top":   False,
    "axes.spines.right": False,
    "figure.dpi":   150,
})

PALETTE   = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728"]
MARKERS   = ["o", "s", "^", "D"]
Q_LEVELS  = [15, 30, 50, 70]
METODOS   = ["JPEG", "WebP", "ROI Colores", "ROI IA (YOLO)"]

OUTPUT_DIR = Path(__file__).parent / "figuras_mos"
OUTPUT_DIR.mkdir(exist_ok=True)

# ─────────────────────────────────────────────────────────────────────────────
# FASE 2 – Análisis Principal: Método vs. Nivel Q (promediando escenarios)
# ─────────────────────────────────────────────────────────────────────────────

df_global = (
    df_mos
    .groupby(["Metodo", "Q"], as_index=False)
    .agg(MOS_P1=("MOS_P1", "mean"), MOS_P2=("MOS_P2", "mean"))
)

fig, axes = plt.subplots(1, 2, figsize=(13, 5), sharey=False)

for ax, col, titulo in zip(
    axes,
    ["MOS_P1", "MOS_P2"],
    ["(A) Calidad Visual Global", "(B) Inteligibilidad del Evento"],
):
    for metodo, color, marker in zip(METODOS, PALETTE, MARKERS):
        sub = df_global[df_global["Metodo"] == metodo].sort_values("Q")
        ax.plot(sub["Q"], sub[col], color=color, marker=marker,
                linewidth=2, markersize=7, label=metodo)

    ax.set_xlim(10, 75)
    ax.set_ylim(1, 5)
    ax.set_xticks(Q_LEVELS)
    ax.set_yticks([1, 2, 3, 4, 5])
    ax.set_xlabel("Nivel de Calidad Q", fontsize=11)
    ax.set_ylabel("MOS (1 – 5)", fontsize=11)
    ax.set_title(titulo, fontsize=12, fontweight="bold")
    ax.legend(title="Método", fontsize=9, title_fontsize=9)
    ax.axhline(3, color="gray", linestyle="--", linewidth=0.8, alpha=0.6)

fig.suptitle(
    "MOS promedio por Método de Compresión vs. Nivel Q\n(promedio de los 3 escenarios)",
    fontsize=13, fontweight="bold", y=1.01
)
fig.tight_layout()
fig.savefig(OUTPUT_DIR / "fase2_metodo_vs_Q.png", bbox_inches="tight")
plt.show()
print("✓ Figura fase2_metodo_vs_Q.png guardada.")

# ─────────────────────────────────────────────────────────────────────────────
# FASE 3 – Robustez por Escenario a Q=30
# ─────────────────────────────────────────────────────────────────────────────

df_q30 = df_mos[df_mos["Q"] == 30].copy()

ESCENARIOS  = ["Alta Luminancia", "Baja Luminancia", "Con Interferentes"]
x = np.arange(len(ESCENARIOS))
width = 0.18

fig, ax = plt.subplots(figsize=(10, 5))

for i, (metodo, color) in enumerate(zip(METODOS, PALETTE)):
    vals = []
    for esc in ESCENARIOS:
        row = df_q30[(df_q30["Escenario"] == esc) & (df_q30["Metodo"] == metodo)]
        vals.append(row["MOS_P2"].values[0] if len(row) else np.nan)
    offset = (i - 1.5) * width
    bars = ax.bar(x + offset, vals, width=width * 0.9, color=color,
                  label=metodo, edgecolor="white", linewidth=0.6)
    for bar, v in zip(bars, vals):
        if not np.isnan(v):
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.05,
                    f"{v:.2f}", ha="center", va="bottom", fontsize=7.5)

ax.set_xticks(x)
ax.set_xticklabels(ESCENARIOS, fontsize=11)
ax.set_ylim(1, 5.5)
ax.set_yticks([1, 2, 3, 4, 5])
ax.set_ylabel("MOS – P2 Inteligibilidad (1 – 5)", fontsize=11)
ax.set_xlabel("Escenario", fontsize=11)
ax.set_title(
    "Inteligibilidad del Evento por Escenario y Método (Q = 30)",
    fontsize=12, fontweight="bold"
)
ax.legend(title="Método", fontsize=9, title_fontsize=9, loc="lower right")
fig.tight_layout()
fig.savefig(OUTPUT_DIR / "fase3_robustez_escenario_Q30.png", bbox_inches="tight")
plt.show()
print("✓ Figura fase3_robustez_escenario_Q30.png guardada.")

# ─────────────────────────────────────────────────────────────────────────────
# FASE 4 – Cruce MOS vs. Tamaño de Archivo (scatter)
# ─────────────────────────────────────────────────────────────────────────────
# Placeholder: agrega la columna Tamaño_KB a df_global antes de ejecutar.
# Si ya tienes el CSV de métricas de Phase 1, descomenta el bloque de merge.
# ─────────────────────────────────────────────────────────────────────────────

# ── Opción A: cargar tamaños desde metricas_tesis.csv (Phase 1) ─────────────
METRICS_CSV = Path(__file__).parent.parent / "metricas_tesis.csv"

if METRICS_CSV.exists():
    df_metrics = pd.read_csv(METRICS_CSV)

    # Normalizar nombres de método para hacer match con FORMS_MAP
    # IMPORTANTE: en metricas_tesis.csv los valores son MAYÚSCULAS
    metodo_map = {
        "JPEG":   "JPEG",
        "WEBP":   "WebP",
        "ROI":    "ROI Colores",
        "ROI_IA": "ROI IA (YOLO)",
    }
    df_metrics["Metodo_norm"] = df_metrics["Metodo"].map(metodo_map)

    # Filtrar solo los Q fijos (15, 30, 50, 70) — modo QUALITY
    df_met_q = df_metrics[
        df_metrics["Modo"].str.upper().str.strip() == "QUALITY"
    ].copy()
    df_met_q["Q"] = pd.to_numeric(df_met_q["Calidad"], errors="coerce").astype("Int64")
    df_met_q = df_met_q[df_met_q["Q"].isin(Q_LEVELS)]

    # Promedio de PesoComp (bytes) por Método × Q → convertir a KB
    df_size = (
        df_met_q
        .groupby(["Metodo_norm", "Q"], as_index=False)["PesoComp"]
        .mean()
        .rename(columns={"Metodo_norm": "Metodo", "PesoComp": "Tamano_KB"})
    )
    # PesoComp ya está en KB en el CSV (ver columna PesoOrig ~91 KB)

    df_scatter = df_global.merge(df_size, on=["Metodo", "Q"], how="left")
    size_source = "metricas_tesis.csv (promedio 9 imágenes)"

else:
    # ── Opción B: valores de ejemplo para ejecutar el gráfico sin el CSV ────
    print(
        "\n⚠  metricas_tesis.csv no encontrado. "
        "Usando tamaños de ejemplo para el scatter plot.\n"
        "   Reemplaza la columna Tamano_KB con tus datos reales."
    )
    # Tamaños aproximados en KB (referencia Phase 1):
    ejemplo_sizes = {
        ("JPEG",          15): 3.5,  ("JPEG",          30): 6.8,
        ("JPEG",          50): 11.0, ("JPEG",          70): 19.0,
        ("WebP",          15): 2.8,  ("WebP",          30): 5.2,
        ("WebP",          50): 8.5,  ("WebP",          70): 14.0,
        ("ROI Colores",   15): 1.2,  ("ROI Colores",   30): 1.8,
        ("ROI Colores",   50): 2.8,  ("ROI Colores",   70): 4.5,
        ("ROI IA (YOLO)", 15): 1.3,  ("ROI IA (YOLO)", 30): 1.9,
        ("ROI IA (YOLO)", 50): 2.9,  ("ROI IA (YOLO)", 70): 4.7,
    }
    df_scatter = df_global.copy()
    df_scatter["Tamano_KB"] = df_scatter.apply(
        lambda r: ejemplo_sizes.get((r["Metodo"], r["Q"]), np.nan), axis=1
    )
    size_source = "valores de ejemplo"

# ── Gráfico scatter ───────────────────────────────────────────────────────────
from matplotlib.lines import Line2D

# Verificación de datos antes de graficar
print("\n── df_scatter (datos para scatter) ──")
print(df_scatter[["Metodo", "Q", "MOS_P2", "Tamano_KB"]].to_string(index=False))

q_size_map = {15: 80, 30: 140, 50: 220, 70: 320}

fig, ax = plt.subplots(figsize=(11, 7))

for metodo, color, marker in zip(METODOS, PALETTE, MARKERS):
    sub = df_scatter[df_scatter["Metodo"] == metodo].sort_values("Tamano_KB").dropna(subset=["Tamano_KB", "MOS_P2"])
    if sub.empty:
        print(f"⚠  Sin datos para {metodo}")
        continue
    sizes = [q_size_map.get(int(q), 100) for q in sub["Q"]]
    ax.scatter(
        sub["Tamano_KB"], sub["MOS_P2"],
        s=sizes, c=color, marker=marker, alpha=0.88,
        edgecolors="white", linewidths=0.8, label=metodo, zorder=4,
    )
    # Conectar puntos con línea punteada (trayectoria Q creciente)
    ax.plot(sub["Tamano_KB"], sub["MOS_P2"], color=color,
            linestyle="--", linewidth=0.9, alpha=0.5, zorder=3)
    # Etiquetar Q junto al punto
    for _, r in sub.iterrows():
        ax.annotate(
            f"Q={int(r['Q'])}",
            (r["Tamano_KB"], r["MOS_P2"]),
            textcoords="offset points", xytext=(7, 3),
            fontsize=8, color=color, fontweight="bold",
        )

# Región viable LoRa (< ~3 KB con MPLR 248B, <10 fragmentos)
ax.axvspan(0, 3.0, alpha=0.07, color="green", zorder=1)
ax.axvline(3.0, color="green", linestyle="-.", linewidth=1.3,
           label="Límite práctico LoRa MPLR (~3 KB / 10 frags)", zorder=5)
# Zona de calidad subjetiva aceptable (MOS ≥ 3)
ax.axhline(3.0, color="darkorange", linestyle=":", linewidth=1.3,
           label="Umbral ITU-T aceptable (MOS = 3)", zorder=5)

# Resaltar el punto óptimo: ROI Colores Q=30
opt = df_scatter[(df_scatter["Metodo"] == "ROI Colores") & (df_scatter["Q"] == 30)]
if not opt.empty:
    ax.scatter(opt["Tamano_KB"], opt["MOS_P2"], s=400, c="none",
               edgecolors="black", linewidths=2.5, zorder=6, marker="o")
    ax.annotate("  ★ ÓPTIMO\n  ROI Q=30",
                (opt["Tamano_KB"].values[0], opt["MOS_P2"].values[0]),
                textcoords="offset points", xytext=(12, -18),
                fontsize=9, color="black", fontweight="bold",
                arrowprops=dict(arrowstyle="->", color="black", lw=1.2))

ax.set_ylim(1.0, 5.4)
ax.set_yticks([1, 2, 3, 4, 5])
ax.set_yticklabels(["1-Malo", "2-Pobre", "3-Aceptable", "4-Bueno", "5-Excelente"], fontsize=9)
ax.set_xlabel("Tamaño promedio del archivo comprimido (KB)", fontsize=11)
ax.set_ylabel("MOS – P2 Inteligibilidad del Evento (1–5)", fontsize=11)
ax.set_title(
    f"Trade-off: Inteligibilidad Subjetiva vs. Tamaño de Archivo\n"
    f"(tamaños: {size_source}  |  zona verde = viable LoRa MPLR)",
    fontsize=11, fontweight="bold",
)

legend_q = [
    Line2D([0], [0], marker="o", color="gray", linestyle="none",
           markersize=np.sqrt(s), label=f"Q={q}")
    for q, s in q_size_map.items()
]
leg1 = ax.legend(title="Método", fontsize=9, title_fontsize=9,
                 loc="lower right", framealpha=0.9)
ax.add_artist(leg1)
ax.legend(handles=legend_q, title="Nivel Q\n(tamaño del punto)", fontsize=8,
          title_fontsize=8, loc="upper left", framealpha=0.9)

fig.tight_layout()
fig.savefig(OUTPUT_DIR / "fase4_scatter_mos_vs_tamano.png", bbox_inches="tight")
plt.show()
print("✓ Figura fase4_scatter_mos_vs_tamano.png guardada.")

# ─────────────────────────────────────────────────────────────────────────────
# RESUMEN NUMÉRICO
# ─────────────────────────────────────────────────────────────────────────────
print("\n── MOS global (promedio 3 escenarios) ──")
print(df_global.to_string(index=False))

print("\n── MOS a Q=30 por escenario ──")
print(df_q30[["Escenario", "Metodo", "MOS_P1", "MOS_P2"]].to_string(index=False))

# Exportar tabla maestra a CSV
df_mos.to_csv(OUTPUT_DIR / "mos_maestro.csv", index=False, float_format="%.4f")
df_global.to_csv(OUTPUT_DIR / "mos_global.csv", index=False, float_format="%.4f")
print(f"\n✓ Tablas exportadas en {OUTPUT_DIR}")
