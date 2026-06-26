#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
analizar_resultados.py — Análisis estadístico y figuras publication-ready de la
campaña de Fase 2 (capa de transporte LoRa, RX ⨝ TX).

Lee ``fase2/dataset_maestro_full.csv`` (≈500 filas, lado receptor unido con las
métricas exclusivas del transmisor: columnas ``TX_*``) y produce:

  1. Tabla agregada por celda (Distancia × Modo_Distancia × Metodo × Antena ×
     Protocolo) con media ± IC95% y n, exportada en LaTeX (booktabs). Incluye
     métricas RX (PDR, latencia, RSSI, SNR) y TX (throughput, retransmisiones,
     tiempo de ráfaga).
  2. Figuras estilo Nature (PDF 300 dpi):
       - fig1_latencia_box   : boxplot pareado MPLR vs ARQ (facetas Distancia/Modo).
       - fig2_pdr_barras     : PDR por Metodo × Protocolo (facetas Distancia, IC95%).
       - fig3_rssi_snr_antena: RSSI y SNR con whiskers de σ por Antena (260m/media/roiHSV).
       - fig4_latencia_frags : latencia vs nº de fragmentos (scatter + regresión).
       - fig5_tx_throughput  : throughput y retransmisiones MPLR vs ARQ (lado TX).
  3. Test pareado de Wilcoxon (iteraciones intercaladas) MPLR vs ARQ sobre
     latencia, PDR y throughput TX, con tamaño de efecto y redacción estilo APA.
     Los supuestos se verifican con ``assumption_checks.py`` del skill
     statistical-analysis.

Uso:
    python analizar_resultados.py [--csv dataset_maestro_full.csv] [--out-dir analisis]

Las skills usadas (scientific-visualization, statistical-analysis) se importan si
están disponibles; si no, se aplican estilos/guardados equivalentes localmente.
"""
from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

# La consola de Windows (cp1252) no puede imprimir los símbolos Unicode que
# emiten los scripts de los skills; forzamos UTF-8 en stdout/stderr.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

import matplotlib

matplotlib.use("Agg")  # backend no interactivo (no GUI)
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import pandas as pd
import seaborn as sns
from scipy import stats

# --------------------------------------------------------------------------- #
# 0. Integración con los skills (rutas del usuario; con fallback local)
# --------------------------------------------------------------------------- #
_SKILL_ROOT = Path.home() / ".claude" / "skills"
_VIZ_SCRIPTS = _SKILL_ROOT / "scientific-visualization" / "scripts"
_VIZ_ASSETS = _SKILL_ROOT / "scientific-visualization" / "assets"
_STAT_SCRIPTS = _SKILL_ROOT / "statistical-analysis" / "scripts"
for _p in (_VIZ_SCRIPTS, _VIZ_ASSETS, _STAT_SCRIPTS):
    if _p.is_dir():
        sys.path.insert(0, str(_p))

try:
    from style_presets import apply_publication_style  # type: ignore

    def _apply_style() -> None:
        apply_publication_style("nature")
except Exception:  # fallback: estilo Nature mínimo
    def _apply_style() -> None:
        _style = _VIZ_ASSETS / "nature.mplstyle"
        if _style.is_file():
            plt.style.use(str(_style))
        plt.rcParams.update({
            "font.family": "sans-serif",
            "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
            "font.size": 8, "axes.labelsize": 9, "axes.titlesize": 9,
            "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 7,
            "axes.spines.top": False, "axes.spines.right": False,
            "savefig.dpi": 300, "figure.dpi": 300,
        })

try:
    from figure_export import save_publication_figure  # type: ignore

    def _save_fig(fig, stem: Path) -> None:
        save_publication_figure(fig, str(stem), formats=["pdf", "png"], dpi=300)
except Exception:  # fallback
    def _save_fig(fig, stem: Path) -> None:
        for ext in ("pdf", "png"):
            fig.savefig(f"{stem}.{ext}", dpi=300, bbox_inches="tight")

try:
    from assumption_checks import check_normality  # type: ignore
    _HAVE_ASSUMPTIONS = True
except Exception:
    _HAVE_ASSUMPTIONS = False

try:
    import pingouin as pg
    _HAVE_PG = True
except Exception:
    _HAVE_PG = False

# Paleta Okabe-Ito (colorblind-safe) para los dos protocolos.
PROTO_ORDER = ["MPLR", "ARQ"]
PROTO_COLORS = {"MPLR": "#0072B2", "ARQ": "#D55E00"}

# Celdas de agrupación y métricas reportadas.
CELL_KEYS = ["Distancia", "Modo_Distancia", "Metodo", "Antena", "Protocolo"]
METRICS = {
    "PDR_pct": "PDR (%)",
    "Latencia_Total_s": "Latencia (s)",
    "RSSI_avg_dBm": "RSSI (dBm)",
    "SNR_avg_dB": "SNR (dB)",
    "TX_Throughput_Bps": "Throughput (B/s)",
    "TX_Retransmisiones_Total": "Retransm.",
    "TX_Tiempo_Burst_s": "Tiempo TX (s)",
}

# Columnas TX que deben forzarse a numérico (algunas traen celdas vacías para ARQ).
TX_NUMERIC = [
    "TX_Throughput_Bps", "TX_Tiempo_Burst_s", "TX_Retransmisiones_Total",
    "TX_Frags_Skipped", "TX_Rondas_TX", "TX_PDR_TX_pct", "TX_N_Fragmentos",
    "TX_Peso_Comprimido_B", "TX_ToA_Teorico_ms_frag",
]


# --------------------------------------------------------------------------- #
# 1. Utilidades estadísticas
# --------------------------------------------------------------------------- #
def ci95(series: pd.Series) -> float:
    """Hemi-anchura del IC95% de la media (t de Student). 0 si n<2 o σ=0."""
    x = series.dropna().to_numpy(dtype=float)
    n = x.size
    if n < 2:
        return 0.0
    sem = stats.sem(x)
    if not np.isfinite(sem) or sem == 0:
        return 0.0
    return float(stats.t.ppf(0.975, n - 1) * sem)


def aggregate(df: pd.DataFrame) -> pd.DataFrame:
    """Tabla por celda: media, IC95% y n para cada métrica."""
    rows = []
    for keys, sub in df.groupby(CELL_KEYS, sort=True):
        rec = dict(zip(CELL_KEYS, keys))
        rec["n"] = int(len(sub))
        for col in METRICS:
            rec[f"{col}_mean"] = float(sub[col].mean())
            rec[f"{col}_ci"] = ci95(sub[col])
        rows.append(rec)
    return pd.DataFrame(rows)


def _tex_escape(s: str) -> str:
    return str(s).replace("_", r"\_").replace("%", r"\%")


def export_latex(agg: pd.DataFrame, out: Path) -> None:
    """Exporta la tabla agregada en formato LaTeX booktabs (longtable)."""
    # Precisión por métrica.
    prec = {"PDR_pct": 1, "Latencia_Total_s": 2, "RSSI_avg_dBm": 1,
            "SNR_avg_dB": 2, "TX_Throughput_Bps": 1,
            "TX_Retransmisiones_Total": 1, "TX_Tiempo_Burst_s": 2}

    def cell(r, col):
        p = prec[col]
        return f"${r[f'{col}_mean']:.{p}f} \\pm {r[f'{col}_ci']:.{p}f}$"

    agg = agg.sort_values(CELL_KEYS).reset_index(drop=True)
    head_metrics = " & ".join(_tex_escape(v) for v in METRICS.values())
    col_spec = "lllll r " + "c" * len(METRICS)  # 5 factores + n + métricas
    lines = [
        r"% Generado por analizar_resultados.py — media $\pm$ IC95%.",
        r"\begin{table}[htbp]",
        r"\centering",
        r"\caption{Métricas de transporte por celda experimental "
        r"(media $\pm$ IC95\%). $n$ = repeticiones por celda.}",
        r"\label{tab:metricas_transporte_agg}",
        r"\footnotesize",
        r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{" + col_spec + "}",
        r"\toprule",
        r"Dist. & Modo & Método & Antena & Prot. & $n$ & "
        + head_metrics + r" \\",
        r"\midrule",
    ]
    for _, r in agg.iterrows():
        cols = [
            _tex_escape(r["Distancia"]), _tex_escape(r["Modo_Distancia"]),
            _tex_escape(r["Metodo"]), _tex_escape(r["Antena"]),
            _tex_escape(r["Protocolo"]), str(int(r["n"])),
        ] + [cell(r, c) for c in METRICS]
        lines.append(" & ".join(cols) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}", ""]
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"[tabla] LaTeX -> {out}")


# --------------------------------------------------------------------------- #
# 2. Figuras
# --------------------------------------------------------------------------- #
def fig_latencia_box(df: pd.DataFrame, out_dir: Path) -> None:
    """Barras con IC95% de latencia MPLR vs ARQ, facetado por Modo (2 paneles)."""
    modo_order = [m for m in ["Modo 1", "Modo 2"] if m in df["Modo_Distancia"].unique()]
    g = sns.catplot(
        data=df, x="Distancia", y="Latencia_Total_s",
        hue="Protocolo", hue_order=PROTO_ORDER, palette=PROTO_COLORS,
        col="Modo_Distancia", col_order=modo_order,
        kind="bar",
        errorbar=("ci", 95), capsize=0.12, err_kws={"linewidth": 1.0},
        edgecolor="black", linewidth=0.5,
        height=3.0, aspect=1.1, legend=False,
    )
    g.set_axis_labels("Distancia", "Latencia total (s)")
    g.set_titles("")
    _handles_lat = [mpatches.Patch(color=PROTO_COLORS[p], label=p) for p in PROTO_ORDER]
    g.axes.flat[0].legend(handles=_handles_lat, title="Protocolo", frameon=True,
                          fontsize=8, loc="upper right", edgecolor="0.7")
    panel_labels = ["(a)", "(b)", "(c)", "(d)"]
    for i, ax in enumerate(g.axes.flat):
        ax.text(0.5, -0.20, panel_labels[i], transform=ax.transAxes,
                ha="center", va="top", fontsize=9, fontweight="bold")
    g.figure.tight_layout()
    _save_fig(g.figure, out_dir / "fig1_latencia_box")
    plt.close(g.figure)
    print("[fig] fig1_latencia_box (CI)")


def fig_pdr_barras(df: pd.DataFrame, out_dir: Path) -> None:
    """Barras de PDR por Metodo × Protocolo, facetado por Distancia, IC95%."""
    met_order = sorted(df["Metodo"].unique())
    g = sns.catplot(
        data=df, x="Metodo", y="PDR_pct", hue="Protocolo",
        order=met_order, hue_order=PROTO_ORDER, palette=PROTO_COLORS,
        col="Distancia", kind="bar", height=2.8, aspect=1.1,
        errorbar=("ci", 95), capsize=0.12, err_kws={"linewidth": 1.0},
        edgecolor="black", linewidth=0.5, legend=False,
    )
    g.set_axis_labels("Método de compresión", "PDR (%)")
    g.set_titles("")
    for ax in g.axes.flat:
        ax.set_ylim(0, 105)
        ax.axhline(100, color="grey", ls=":", lw=0.6, zorder=0)
        for lbl in ax.get_xticklabels():
            lbl.set_rotation(20)
    _handles_pdr = [mpatches.Patch(color=PROTO_COLORS[p], label=p) for p in PROTO_ORDER]
    g.axes.flat[0].legend(handles=_handles_pdr, title="Protocolo", frameon=True,
                          fontsize=7, loc="upper right", edgecolor="0.7")
    panel_labels = ["(a)", "(b)", "(c)", "(d)"]
    for i, ax in enumerate(g.axes.flat):
        ax.text(0.5, -0.32, panel_labels[i], transform=ax.transAxes,
                ha="center", va="top", fontsize=9, fontweight="bold")
    g.figure.tight_layout()
    _save_fig(g.figure, out_dir / "fig2_pdr_barras")
    plt.close(g.figure)
    print("[fig] fig2_pdr_barras")


def fig_rssi_snr_antena(df: pd.DataFrame, out_dir: Path) -> None:
    """RSSI y SNR con whiskers de σ por Antena (subconjunto 260m / Modo 2 / roiHSV)."""
    sub = df[(df["Distancia"] == "260m") & (df["Modo_Distancia"] == "Modo 2")
             & (df["Metodo"] == "roiHSV")].copy()
    if sub.empty:
        print("[fig] fig3 omitida (sin datos 260m/Modo 2/roiHSV)")
        return
    ant_order = [a for a in ["max", "media", "min"] if a in sub["Antena"].unique()]
    # 'max/media/min' en el CSV = mejor/medio/peor RSSI = Dipolo/Fibra/Monopolo.
    ant_labels = {"max": "Dipolo\n(~5 dBi)", "media": u"Látigo omnidir.\n(~10 dBi)",
                  "min": u"Monopolo λ/4\n(~2 dBi)"}
    x = np.arange(len(ant_order))
    fig, axes = plt.subplots(1, 2, figsize=(6.6, 3.0))
    specs = [
        ("RSSI_avg_dBm", "RSSI (dBm)", "#0072B2", (-89.0, -78.0)),
        ("SNR_avg_dB",   "SNR (dB)",   "#009E73", (8.5, 11.0)),
    ]
    for ax, (col, ylab, color, ylim) in zip(axes, specs):
        means = [sub.loc[sub["Antena"] == a, col].mean() for a in ant_order]
        sigmas = [sub.loc[sub["Antena"] == a, col].std(ddof=1) for a in ant_order]
        sigmas = [0.0 if not np.isfinite(s) else s for s in sigmas]
        ax.bar(x, means, yerr=sigmas, capsize=4, color=color,
               edgecolor="black", linewidth=0.5, error_kw={"linewidth": 1.0})
        for xi, a in zip(x, ant_order):
            v = sub.loc[sub["Antena"] == a, col].to_numpy()
            ax.scatter(np.full_like(v, xi, dtype=float)
                       + np.random.uniform(-0.08, 0.08, v.size),
                       v, color="black", alpha=0.3, s=6, zorder=3)
        ax.set_xticks(x)
        ax.set_xticklabels([ant_labels.get(a, a) for a in ant_order], fontsize=7)
        ax.set_ylabel(ylab)
        ax.set_xlabel("")
        ax.set_ylim(ylim)
    for i, ax in enumerate(axes):
        ax.text(0.5, -0.24, f"({'ab'[i]})", transform=ax.transAxes,
                ha="center", va="top", fontsize=9, fontweight="bold")
    fig.tight_layout()
    _save_fig(fig, out_dir / "fig3_rssi_snr_antena")
    plt.close(fig)
    print("[fig] fig3_rssi_snr_antena")


def fig_latencia_frags(df: pd.DataFrame, out_dir: Path) -> None:
    """Latencia vs nº de fragmentos esperados (scatter + regresión por protocolo)."""
    fig, ax = plt.subplots(figsize=(4.0, 3.0))
    for proto in PROTO_ORDER:
        s = df[df["Protocolo"] == proto]
        sns.regplot(
            data=s, x="Fragmentos_Esperados", y="Latencia_Total_s",
            ax=ax, color=PROTO_COLORS[proto], label=proto,
            scatter_kws={"alpha": 0.35, "s": 14, "edgecolor": "none"},
            line_kws={"linewidth": 1.4}, ci=95,
        )
    # R de Pearson global (informativo)
    r, p = stats.pearsonr(df["Fragmentos_Esperados"], df["Latencia_Total_s"])
    ax.set_xlabel("Nº de fragmentos esperados")
    ax.set_ylabel("Latencia total (s)")
    ax.set_title(f"Latencia vs fragmentos (r = {r:.2f})")
    ax.legend(frameon=False, title="Protocolo")
    fig.tight_layout()
    _save_fig(fig, out_dir / "fig4_latencia_frags")
    plt.close(fig)
    print(f"[fig] fig4_latencia_frags (Pearson r={r:.3f}, p={p:.2e})")


def fig_tx_throughput(df: pd.DataFrame, out_dir: Path) -> None:
    """Métricas del transmisor MPLR vs ARQ: throughput (B/s) y retransmisiones.

    Explota las columnas TX_* recién unidas. Faceta por Distancia × Modo para
    que la comparación sea 'peras con peras' (mismo PHY dentro de cada faceta)."""
    fig, axes = plt.subplots(1, 2, figsize=(6.8, 3.0))

    # (a) Throughput efectivo en el TX, por protocolo y distancia.
    sns.barplot(
        data=df, x="Distancia", y="TX_Throughput_Bps", hue="Protocolo",
        hue_order=PROTO_ORDER, palette=PROTO_COLORS, ax=axes[0],
        errorbar=("ci", 95), capsize=0.12, err_kws={"linewidth": 1.0},
        edgecolor="black", linewidth=0.5,
    )
    axes[0].set_xlabel("Distancia")
    axes[0].set_ylabel("Throughput TX (B/s)")
    axes[0].legend(frameon=False, title="Protocolo", fontsize=6)

    # (b) Retransmisiones por protocolo (métrica comparable en ambos).
    sns.barplot(
        data=df, x="Distancia", y="TX_Retransmisiones_Total", hue="Protocolo",
        hue_order=PROTO_ORDER, palette=PROTO_COLORS, ax=axes[1],
        errorbar=("ci", 95), capsize=0.12, err_kws={"linewidth": 1.0},
        edgecolor="black", linewidth=0.5,
    )
    axes[1].set_xlabel("Distancia")
    axes[1].set_ylabel("Fragmentos retransmitidos")
    if axes[1].get_legend() is not None:
        axes[1].get_legend().remove()

    for i, ax in enumerate(axes):
        ax.text(0.5, -0.18, f"({'ab'[i]})", transform=ax.transAxes,
                ha="center", va="top", fontsize=9, fontweight="bold")
    fig.tight_layout()
    _save_fig(fig, out_dir / "fig5_tx_throughput")
    plt.close(fig)
    print("[fig] fig5_tx_throughput")


# --------------------------------------------------------------------------- #
# 3. Test pareado de Wilcoxon (iteraciones intercaladas)
# --------------------------------------------------------------------------- #
PAIR_KEYS = ["Distancia", "Modo_Distancia", "Metodo", "Antena"]


def build_pairs(df: pd.DataFrame, value_col: str) -> pd.DataFrame:
    """Empareja MPLR vs ARQ por (celda física, Iteracion). Devuelve x=MPLR, y=ARQ."""
    piv = (df.pivot_table(index=PAIR_KEYS + ["Iteracion"],
                          columns="Protocolo", values=value_col, aggfunc="mean")
           .dropna(subset=PROTO_ORDER).reset_index())
    return piv


def apa_effect_label(r: float) -> str:
    a = abs(r)
    if a < 0.3:
        return "pequeño"
    if a < 0.5:
        return "mediano"
    return "grande"


def wilcoxon_report(df: pd.DataFrame, value_col: str, nice: str,
                    lines: list[str]) -> None:
    """Wilcoxon pareado MPLR vs ARQ + tamaño de efecto + redacción APA."""
    pairs = build_pairs(df, value_col)
    x = pairs["MPLR"].to_numpy(float)   # MPLR
    y = pairs["ARQ"].to_numpy(float)    # ARQ
    n = x.size
    diff = x - y
    n_nonzero = int(np.count_nonzero(diff))

    lines.append(f"\n### {nice}  (MPLR vs ARQ, pares = {n}, no nulos = {n_nonzero})")
    lines.append(f"Medianas — MPLR = {np.median(x):.3f}, ARQ = {np.median(y):.3f}; "
                 f"mediana de la diferencia (MPLR−ARQ) = {np.median(diff):.3f}.")

    # --- Supuesto de normalidad de las diferencias (justifica usar Wilcoxon) ---
    if _HAVE_ASSUMPTIONS and n_nonzero >= 3:
        try:
            res = check_normality(pd.Series(diff), name=f"Δ {nice}",
                                  alpha=0.05, plot=False)
            lines.append(f"Supuesto (assumption_checks.py) — normalidad de las "
                         f"diferencias: {res['interpretation']} "
                         f"{res.get('recommendation', '')}".strip())
        except Exception as e:  # pragma: no cover
            lines.append(f"Supuesto: no evaluable ({e}).")
    else:
        try:
            w, pw = stats.shapiro(diff)
            verdict = "no normal" if pw < 0.05 else "compatible con normal"
            lines.append(f"Supuesto — Shapiro-Wilk de las diferencias: "
                         f"W = {w:.3f}, p = {pw:.3f} ({verdict}); "
                         f"se usa Wilcoxon (no paramétrico pareado).")
        except Exception as e:
            lines.append(f"Supuesto: no evaluable ({e}).")

    # --- Test de Wilcoxon ---
    if n_nonzero == 0:
        lines.append("Todas las diferencias son nulas: protocolos idénticos en "
                     "esta métrica; el test de Wilcoxon no es aplicable.")
        return

    if _HAVE_PG:
        res = pg.wilcoxon(x, y, alternative="two-sided").iloc[0]

        def _col(*names):
            for nm in names:
                if nm in res.index:
                    return float(res[nm])
            raise KeyError(names)

        W = _col("W_val", "W-val")          # nombre cambió entre versiones
        p = _col("p_val", "p-val")
        eff_r = _col("RBC")                  # rank-biserial (tamaño de efecto)
        cles = _col("CLES")
    else:
        W, p = stats.wilcoxon(x, y, zero_method="wilcox",
                              alternative="two-sided")
        # r = Z / sqrt(N) a partir de la aproximación normal.
        _, p_n = stats.wilcoxon(x, y, zero_method="wilcox",
                                correction=True, mode="approx")
        z = stats.norm.isf(p_n / 2)
        eff_r = float(z / np.sqrt(n_nonzero))
        cles = float(np.mean(x[:, None] > y[None, :]))

    sig = "<.001" if p < 0.001 else f"= {p:.3f}"
    lines.append(
        f"**APA** — Una prueba de Wilcoxon de rangos con signo para muestras "
        f"relacionadas indicó que la {nice.lower()} {'difiere' if p < 0.05 else 'no difiere'} "
        f"significativamente entre MPLR y ARQ, "
        f"$W = {W:.1f}$, $p {sig}$, $r = {eff_r:.2f}$ "
        f"(efecto {apa_effect_label(eff_r)}), CLES = {cles:.2f}, $N = {n_nonzero}$."
    )


def run_wilcoxon(df: pd.DataFrame, out: Path) -> None:
    lines = ["# Test pareado de Wilcoxon — MPLR vs ARQ (iteraciones intercaladas)",
             "",
             "Emparejamiento por (Distancia, Modo_Distancia, Metodo, Antena, "
             "Iteracion). Tamaño de efecto: correlación rango-biserial pareada "
             f"(r). Motor: {'pingouin' if _HAVE_PG else 'scipy'}.",
             ""]
    lines.append("## Global (todas las celdas físicas)")
    wilcoxon_report(df, "Latencia_Total_s", "Latencia total", lines)
    wilcoxon_report(df, "PDR_pct", "PDR", lines)
    wilcoxon_report(df, "TX_Throughput_Bps", "Throughput TX", lines)

    # Desglose por distancia (robustez).
    for dist in sorted(df["Distancia"].unique()):
        sub = df[df["Distancia"] == dist]
        lines.append(f"\n## Distancia = {dist}")
        wilcoxon_report(sub, "Latencia_Total_s", "Latencia total", lines)
        wilcoxon_report(sub, "PDR_pct", "PDR", lines)
        wilcoxon_report(sub, "TX_Throughput_Bps", "Throughput TX", lines)

    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"[test] Wilcoxon -> {out}")
    print("\n".join(l for l in lines if l.startswith("**APA**")))


# --------------------------------------------------------------------------- #
# 4. Main
# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    here = Path(__file__).resolve().parent
    ap.add_argument("--csv", default=str(here / "dataset_maestro_full.csv"))
    ap.add_argument("--out-dir", default=str(here / "analisis"))
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    fig_dir = out_dir / "figuras"
    tab_dir = out_dir / "tablas"
    for d in (fig_dir, tab_dir):
        d.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(args.csv)
    df["Protocolo"] = df["Protocolo"].astype(str).str.upper()
    # Las columnas TX_* pueden venir como texto (celdas vacías para ARQ en los
    # campos exclusivos de MPLR); se fuerzan a numérico para los agregados.
    for col in TX_NUMERIC:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    # Etiquetas de modo para el informe: corta -> Modo 1, media -> Modo 2.
    df["Modo_Distancia"] = (df["Modo_Distancia"]
                            .map({"corta": "Modo 1", "media": "Modo 2"})
                            .fillna(df["Modo_Distancia"]))
    print(f"[load] {args.csv}: {len(df)} filas, "
          f"{df['Protocolo'].value_counts().to_dict()}")

    np.random.seed(0)  # jitter reproducible
    _apply_style()
    sns.set_theme(style="ticks", context="paper")

    # 1) Tabla agregada -> LaTeX (+ CSV de respaldo)
    agg = aggregate(df)
    agg.to_csv(tab_dir / "tabla_agregada.csv", index=False)
    export_latex(agg, tab_dir / "tabla_agregada.tex")

    # 2) Figuras
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fig_latencia_box(df, fig_dir)
        fig_pdr_barras(df, fig_dir)
        fig_rssi_snr_antena(df, fig_dir)
        fig_latencia_frags(df, fig_dir)
        fig_tx_throughput(df, fig_dir)

    # 3) Test de Wilcoxon (con supuestos)
    run_wilcoxon(df, tab_dir / "wilcoxon_mplr_vs_arq.md")

    print(f"\n[OK] Resultados en: {out_dir}")


if __name__ == "__main__":
    main()
