"""
generar_figura_mos_pub.py
══════════════════════════════════════════════════════════════════════════════
Figura MOS publication-ready para la Evaluación Subjetiva Post-Transmisión
(ES2). Estilo idéntico al de ``analizar_resultados.py`` de la Fase 2:
  - seaborn ``ticks`` / ``paper``
  - Nature mplstyle (skill scientific-visualization)
  - Paleta Okabe-Ito (#0072B2 / #D55E00) — coherente con las figuras de
    transporte ya incluidas en la tesis.
  - Salida en PDF (300 dpi) y PNG (300 dpi) para LaTeX.

Uso:
    python generar_figura_mos_pub.py
"""

from __future__ import annotations
import csv
import sys
import warnings
from pathlib import Path

import io
import sys as _sys
for _s in (_sys.stdout, _sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import pandas as pd
import seaborn as sns
from scipy import stats

# ── Integración con skill scientific-visualization (con fallback) ─────────────
_SKILL_ROOT  = Path.home() / ".claude" / "skills"
_VIZ_SCRIPTS = _SKILL_ROOT / "scientific-visualization" / "scripts"
_VIZ_ASSETS  = _SKILL_ROOT / "scientific-visualization" / "assets"
for _p in (_VIZ_SCRIPTS, _VIZ_ASSETS):
    if _p.is_dir():
        sys.path.insert(0, str(_p))

try:
    from style_presets import apply_publication_style   # type: ignore
    def _apply_style() -> None:
        apply_publication_style("nature")
except Exception:
    def _apply_style() -> None:
        _s = _VIZ_ASSETS / "nature.mplstyle"
        if _s.is_file():
            plt.style.use(str(_s))
        plt.rcParams.update({
            "font.family":        "sans-serif",
            "font.sans-serif":    ["Arial", "Helvetica", "DejaVu Sans"],
            "font.size":          8,
            "axes.labelsize":     9,
            "axes.titlesize":     9,
            "xtick.labelsize":    7,
            "ytick.labelsize":    7,
            "legend.fontsize":    7,
            "axes.spines.top":    False,
            "axes.spines.right":  False,
            "savefig.dpi":        300,
            "figure.dpi":         150,
        })

try:
    from figure_export import save_publication_figure   # type: ignore
    def _save(fig, stem: Path) -> None:
        save_publication_figure(fig, str(stem), formats=["pdf", "png"], dpi=300)
except Exception:
    def _save(fig, stem: Path) -> None:
        for ext in ("pdf", "png"):
            fig.savefig(f"{stem}.{ext}", dpi=300, bbox_inches="tight")

# ── Paleta Okabe-Ito (idéntica a las figuras de transporte) ───────────────────
C_EST  = "#0072B2"   # azul  (= MPLR en Fase 2)
C_EXP  = "#D55E00"   # naranja (= ARQ en Fase 2)
C_THR  = "#555555"   # gris para el umbral ITU-T

# ── Rutas ─────────────────────────────────────────────────────────────────────
HERE = Path(__file__).parent
OUT  = HERE / "figuras_mos_es2"
OUT.mkdir(exist_ok=True)

# ── Mapeo de etiquetas de respuesta ──────────────────────────────────────────
LABEL_MAP = {
    "1 - Malo": 1, "2 - Pobre": 2, "3 - Aceptable": 3,
    "4 - Bueno": 4, "5 - Excelente": 5,
}

TECNICAS_SHORT = ["ROI-HSV", "JPEG", "WebP", "ROI-YOLO"]


def parse_score(val: str) -> int | None:
    v = str(val).strip()
    for k, n in LABEL_MAP.items():
        if k in v:
            return n
    return None


def load_csv(fname: str) -> list[list[int]]:
    """Lee el CSV y devuelve lista de listas de 8 puntuaciones (M1P1…M4P2)."""
    rows: list[list[int]] = []
    with open(HERE / fname, encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)
        for row in reader:
            if len(row) < 10:
                continue
            scores = [parse_score(row[i]) for i in range(2, 10)]
            if any(s is None for s in scores):
                continue
            rows.append(scores)  # type: ignore[arg-type]
    return rows


def ci95(arr: np.ndarray) -> float:
    """Semiancho del IC 95 % (t de Student). Devuelve 0 si n < 2."""
    n = len(arr)
    if n < 2:
        return 0.0
    se = stats.sem(arr)
    return float(stats.t.ppf(0.975, n - 1) * se)


def group_stats(data: list[list[int]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Devuelve (medias, IC95, desv. estándar) para las 4 técnicas × 2 preguntas."""
    # Índices: P1 = offset 0, P2 = offset 1 para cada muestra mi
    mus  = np.zeros((4, 2))
    cis  = np.zeros((4, 2))
    stds = np.zeros((4, 2))
    for mi in range(4):
        for pi in range(2):
            vals = np.array([row[mi * 2 + pi] for row in data])
            mus[mi, pi]  = vals.mean()
            cis[mi, pi]  = ci95(vals)
            stds[mi, pi] = vals.std(ddof=1)
    return mus, cis, stds


# ── Carga ─────────────────────────────────────────────────────────────────────
est_data = load_csv("ES2_EST (respuestas) - Respuestas de formulario 1.csv")
exp_data = load_csv("ES2_EXP (respuestas) - Respuestas de formulario 1.csv")
n_est, n_exp = len(est_data), len(exp_data)
print(f"Respondentes válidos — Estudiantes: {n_est}  |  Profesionales: {n_exp}")

est_mu, est_ci, _   = group_stats(est_data)
exp_mu, exp_ci, _   = group_stats(exp_data)

# ── Estilo ────────────────────────────────────────────────────────────────────
_apply_style()
sns.set_theme(style="ticks", context="paper")

# ── Figura ────────────────────────────────────────────────────────────────────
x    = np.arange(4)
w    = 0.32
cap  = dict(capsize=4, elinewidth=0.9, capthick=0.9)

fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.0), sharey=True)

panel_labels = ["(a)", "(b)"]
for col, ax in enumerate(axes):
    mu_est = est_mu[:, col]
    ci_est = est_ci[:, col]
    mu_exp = exp_mu[:, col]
    ci_exp = exp_ci[:, col]

    ax.bar(x - w / 2, mu_est, w,
           color=C_EST, alpha=0.85, edgecolor="black",
           linewidth=0.5, zorder=3)
    ax.bar(x + w / 2, mu_exp, w,
           color=C_EXP, alpha=0.85, edgecolor="black",
           linewidth=0.5, zorder=3)
    ax.errorbar(x - w / 2, mu_est, yerr=ci_est, fmt="none",
                color="black", **cap, zorder=4)
    ax.errorbar(x + w / 2, mu_exp, yerr=ci_exp, fmt="none",
                color="black", **cap, zorder=4)

    # Valores sobre cada barra
    for xi, (me, mx) in enumerate(zip(mu_est, mu_exp)):
        ax.text(xi - w / 2, me + ci_est[xi] + 0.06, f"{me:.2f}",
                ha="center", va="bottom", fontsize=6,
                fontweight="bold", color=C_EST)
        ax.text(xi + w / 2, mx + ci_exp[xi] + 0.06, f"{mx:.2f}",
                ha="center", va="bottom", fontsize=6,
                fontweight="bold", color=C_EXP)

    # Umbral ITU-T MOS = 3
    ax.axhline(3, color=C_THR, linestyle="--", linewidth=0.8,
               alpha=0.75, zorder=2)

    ax.set_xticks(x)
    ax.set_xticklabels(TECNICAS_SHORT, fontsize=7)
    ax.set_ylim(0, 5.5)
    ax.set_yticks([1, 2, 3, 4, 5])
    ax.set_yticklabels(["1\n(Malo)", "2\n(Pobre)", "3\n(Acept.)",
                        "4\n(Bueno)", "5\n(Exce.)"], fontsize=6)
    ax.set_ylabel("MOS  (1 – 5)", fontsize=8)
    ax.text(0.5, -0.18, panel_labels[col], transform=ax.transAxes,
            ha="center", va="top", fontsize=9, fontweight="bold")

# Leyenda única en panel (a) — con handles explícitos
patch_est = mpatches.Patch(color=C_EST, alpha=0.85,
                            label=f"Estudiantes (n = {n_est})")
patch_exp = mpatches.Patch(color=C_EXP, alpha=0.85,
                            label=f"Profesionales (n = {n_exp})")
thr_line  = plt.Line2D([0], [0], color=C_THR, linestyle="--",
                        linewidth=0.8, label="Umbral ITU-T (MOS = 3)")
axes[0].legend(handles=[patch_est, patch_exp, thr_line],
               fontsize=7, frameon=True, loc="upper right", edgecolor="0.7")

# Panel (b) sin eje Y duplicado
axes[1].set_ylabel("")

fig.tight_layout()

stem = OUT / "fig_mos_es2_grupos"
with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    _save(fig, stem)
plt.close(fig)
print(f"Guardado: {stem}.pdf  y  {stem}.png")
