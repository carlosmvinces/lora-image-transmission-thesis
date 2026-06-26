"""
Análisis MOS - Evaluación Subjetiva Post-Transmisión (ES2)
Tesis: Evaluación de transmisión de imágenes LoRa para monitorización de emergencias

4 técnicas de compresión a Q=30, evaluadas por dos grupos:
  - Estudiantes de ingeniería (n=30)
  - Profesionales en gestión de riesgos (n=28)

Cada muestra tiene dos preguntas:
  P1 - Claridad visual general de la imagen
  P2 - Claridad del evento (inteligibilidad de fuego)

Orden de muestras en el formulario:
  Muestra 1 = ROI-HSV   Q=30
  Muestra 2 = JPEG      Q=30
  Muestra 3 = WebP      Q=30
  Muestra 4 = ROI-YOLO  Q=30
"""

import csv
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path

# ─────────────────────────────────────────────────────────────────────────────
# Configuración
# ─────────────────────────────────────────────────────────────────────────────

TECNICAS = ["ROI-HSV\nQ=30", "JPEG\nQ=30", "WebP\nQ=30", "ROI-YOLO\nQ=30"]
TECNICAS_SHORT = ["ROI-HSV", "JPEG", "WebP", "ROI-YOLO"]

LABEL_MAP = {
    "1 - Malo": 1, "2 - Pobre": 2, "3 - Aceptable": 3,
    "4 - Bueno": 4, "5 - Excelente": 5,
}

HERE = Path(__file__).parent
OUTPUT_DIR = HERE / "figuras_mos_es2"
OUTPUT_DIR.mkdir(exist_ok=True)

plt.rcParams.update({
    "font.family":           "serif",
    "axes.grid":             True,
    "grid.alpha":            0.4,
    "axes.spines.top":       False,
    "axes.spines.right":     False,
    "figure.dpi":            150,
})

# ─────────────────────────────────────────────────────────────────────────────
# Carga de datos
# ─────────────────────────────────────────────────────────────────────────────

def parse_score(val):
    v = str(val).strip()
    for k in LABEL_MAP:
        if k in v:
            return LABEL_MAP[k]
    return None


def load_csv(fname):
    """Carga el CSV y devuelve lista de listas de 8 valores (M1P1,M1P2,...,M4P2)."""
    rows = []
    with open(HERE / fname, encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)  # encabezado
        for row in reader:
            if len(row) < 10:
                continue
            scores = [parse_score(row[i]) for i in range(2, 10)]
            if any(s is None for s in scores):
                continue
            rows.append(scores)
    return rows


est_data = load_csv("ES2_EST (respuestas) - Respuestas de formulario 1.csv")
exp_data = load_csv("ES2_EXP (respuestas) - Respuestas de formulario 1.csv")

n_est = len(est_data)
n_exp = len(exp_data)
print(f"Respondentes validos - Estudiantes: {n_est}  |  Expertos: {n_exp}")

# ─────────────────────────────────────────────────────────────────────────────
# Cálculo de MOS (media) y desviación estándar
# Índices en cada fila: [M1P1, M1P2, M2P1, M2P2, M3P1, M3P2, M4P1, M4P2]
# ─────────────────────────────────────────────────────────────────────────────

def mos(data, muestra_idx, pregunta_offset):
    """Extrae puntajes de una muestra/pregunta y devuelve (media, std)."""
    vals = [row[muestra_idx * 2 + pregunta_offset] for row in data]
    return np.mean(vals), np.std(vals, ddof=1)


# P1 = calidad (offset 0), P2 = legibilidad (offset 1)
est_cal = [mos(est_data, i, 0) for i in range(4)]
est_leg = [mos(est_data, i, 1) for i in range(4)]
exp_cal = [mos(exp_data, i, 0) for i in range(4)]
exp_leg = [mos(exp_data, i, 1) for i in range(4)]

# ─────────────────────────────────────────────────────────────────────────────
# Tabla resumen en consola
# ─────────────────────────────────────────────────────────────────────────────

print("\nMOS post-transmision (media +/- desv. std)")
print(f"{'Tecnica':<12}  {'EST Cal':>12}  {'EST Leg':>12}  {'EXP Cal':>12}  {'EXP Leg':>12}")
print("-" * 62)
for i, t in enumerate(TECNICAS_SHORT):
    print(f"{t:<12}  {est_cal[i][0]:5.2f}+/-{est_cal[i][1]:.2f}  "
          f"{est_leg[i][0]:5.2f}+/-{est_leg[i][1]:.2f}  "
          f"{exp_cal[i][0]:5.2f}+/-{exp_cal[i][1]:.2f}  "
          f"{exp_leg[i][0]:5.2f}+/-{exp_leg[i][1]:.2f}")

# ─────────────────────────────────────────────────────────────────────────────
# Figura: barras agrupadas — dos paneles (Calidad | Legibilidad)
# ─────────────────────────────────────────────────────────────────────────────

x = np.arange(4)
w = 0.32
cap = dict(capsize=4, elinewidth=1.2, capthick=1.2)

C_EST = "#2196F3"
C_EXP = "#E53935"

fig, axes = plt.subplots(1, 2, figsize=(13, 5), sharey=True)
fig.suptitle(
    "Evaluación Subjetiva Post-Transmisión — MOS por técnica de compresión (Q = 30)\n"
    f"Estudiantes (n={n_est}) vs. Profesionales en gestión de riesgos (n={n_exp})",
    fontsize=12, fontweight="bold", y=1.02,
)

for ax, mos_est, mos_exp, titulo in zip(
    axes,
    [est_cal, est_leg],
    [exp_cal, exp_leg],
    ["(A) Claridad visual general de la imagen",
     "(B) Claridad del evento (inteligibilidad de fuego)"],
):
    mu_est = [v[0] for v in mos_est]
    sd_est = [v[1] for v in mos_est]
    mu_exp = [v[0] for v in mos_exp]
    sd_exp = [v[1] for v in mos_exp]

    ax.bar(x - w/2, mu_est, w, label=f"Estudiantes (n={n_est})",
           color=C_EST, alpha=0.85, zorder=3)
    ax.bar(x + w/2, mu_exp, w, label=f"Profesionales (n={n_exp})",
           color=C_EXP, alpha=0.85, zorder=3)
    ax.errorbar(x - w/2, mu_est, yerr=sd_est, fmt="none",
                color="black", **cap, zorder=4)
    ax.errorbar(x + w/2, mu_exp, yerr=sd_exp, fmt="none",
                color="black", **cap, zorder=4)

    # Valores encima de cada barra
    for xi, (me, mx) in enumerate(zip(mu_est, mu_exp)):
        ax.text(xi - w/2, me + 0.08, f"{me:.2f}", ha="center",
                va="bottom", fontsize=8, color=C_EST, fontweight="bold")
        ax.text(xi + w/2, mx + 0.08, f"{mx:.2f}", ha="center",
                va="bottom", fontsize=8, color=C_EXP, fontweight="bold")

    ax.axhline(3, color="gray", linestyle="--", linewidth=1.0,
               alpha=0.7, zorder=2, label="Umbral aceptable (MOS=3)")
    ax.set_xticks(x)
    ax.set_xticklabels(TECNICAS, fontsize=10)
    ax.set_ylim(0, 6.2)
    ax.set_yticks([1, 2, 3, 4, 5])
    ax.set_yticklabels(["1\nMalo", "2\nPobre", "3\nAceptable", "4\nBueno", "5\nExcelente"],
                       fontsize=9)
    ax.set_ylabel("MOS  (1 – 5)", fontsize=11)
    ax.set_title(titulo, fontsize=11, fontweight="bold")
    ax.legend(fontsize=9, loc="upper left")

plt.tight_layout()
out = OUTPUT_DIR / "ES2_MOS_barras.png"
fig.savefig(out, bbox_inches="tight")
print(f"\nFigura guardada: {out}")
plt.show()
