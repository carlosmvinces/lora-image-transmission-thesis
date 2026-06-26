"""
generar_figuras.py
══════════════════════════════════════════════════════════════════════════════
Genera las figuras académicas para la Fase 2 (Capa de Transporte) de la tesis,
calculando TODOS los valores a partir de ``dataset_maestro_full.csv`` (RX ⨝ TX);
ya no hay números hardcodeados.

Salida:
  resultados_fase2/fig_arq_vs_mplr.pdf   — Fig. 1: ARQ vs MPLR (stacked bar)
  resultados_fase2/fig_roi_latencia.pdf  — Fig. 2: Impacto ROI (doble eje)
  (+ versiones .png a 300 DPI para revisión rápida)

Las celdas representativas se eligen con las constantes CELDA_* de abajo; los
títulos (SF/BW/MTU) y todos los valores se derivan del dataset.

Uso:
  python fase2/generar_figuras.py [--csv dataset_maestro_full.csv]
"""

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # backend sin pantalla (servidor/Pi)

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import pandas as pd

# ── Rutas ─────────────────────────────────────────────────────────────────────
HERE = Path(__file__).resolve().parent
OUT = Path("resultados_fase2")
OUT.mkdir(exist_ok=True)

# ── Celdas representativas (factores) para cada figura ────────────────────────
# Fig. 1 — comparativa de protocolos sobre el codec ganador de Fase 1 (ROI-HSV),
#          modo media a 260 m (la celda más replicada, n=40 por protocolo).
CELDA_PROTO = {"Distancia": "260m", "Modo_Distancia": "media", "Metodo": "roiHSV"}
# Fig. 2 — impacto del preprocesamiento ROI: imagen completa (WebP) vs ROI-HSV,
#          ambos bajo MPLR en el mismo PHY (modo corta a 260 m).
CELDA_ROI = {"Distancia": "260m", "Modo_Distancia": "corta", "Protocolo": "MPLR"}
METODO_COMPLETO = "webp"     # "imagen completa" de referencia
METODO_ROI = "roiHSV"        # imagen con región de interés

# ── Paleta colorblind-friendly (Wong 2011) ────────────────────────────────────
C_BLUE   = "#0072B2"
C_ORANGE = "#E69F00"
C_GREEN  = "#009E73"
C_GRAY   = "#555555"

# ── Estilo global ─────────────────────────────────────────────────────────────
plt.rcParams.update({
    "font.family":        "serif",
    "font.size":          11,
    "axes.labelsize":     12,
    "axes.titlesize":     12,
    "xtick.labelsize":    11,
    "ytick.labelsize":    11,
    "legend.fontsize":    10,
    "figure.dpi":         150,   # pantalla; savefig usa su propio DPI
    "savefig.dpi":        300,
    "savefig.bbox":       "tight",
    "axes.spines.top":    False,
    "axes.spines.right":  False,
})

# Columnas TX que deben forzarse a numérico.
_NUM = ["TX_Tiempo_Burst_s", "TX_ToA_Teorico_ms_frag", "TX_N_Fragmentos",
        "TX_Peso_Comprimido_B", "Latencia_Total_s", "Fragmentos_Esperados",
        "PDR_pct"]


def cargar(csv_path: Path) -> pd.DataFrame:
    df = pd.read_csv(csv_path)
    df["Protocolo"] = df["Protocolo"].astype(str).str.upper()
    for c in _NUM:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def _filtra(df: pd.DataFrame, **factores) -> pd.DataFrame:
    sub = df
    for k, v in factores.items():
        sub = sub[sub[k] == v]
    return sub


def _phy_label(sub: pd.DataFrame) -> str:
    """Etiqueta 'SF· · BW· · MTU·' a partir de las columnas reales de la celda."""
    sf = int(sub["SF"].iloc[0])
    bw = int(sub["BW_kHz"].iloc[0])
    mtu = int(sub["MTU_canal_B"].iloc[0])
    return f"SF{sf} · BW {bw} kHz · MTU {mtu} B"


# ═══════════════════════════════════════════════════════════════════════════════
# FIGURA 1 — ARQ Stop-and-Wait vs MPLR Ráfaga (stacked bar, data-driven)
# ═══════════════════════════════════════════════════════════════════════════════
def fig1_arq_vs_mplr(df: pd.DataFrame):
    cell = _filtra(df, **CELDA_PROTO)
    if cell.empty:
        print(f"  [fig1] omitida — sin datos para {CELDA_PROTO}")
        return

    # Tiempo de ráfaga medido (TX) descompuesto en ToA útil + sobrecoste
    # (timeouts/ACKs/BVACK). ToA útil = ToA_teórico × nº fragmentos.
    toa_base, penalty, pdr = [], [], []
    order = ["ARQ", "MPLR"]
    for proto in order:
        s = cell[cell["Protocolo"] == proto]
        n_frag = s["TX_N_Fragmentos"].mean()
        toa_util = (s["TX_ToA_Teorico_ms_frag"].mean() / 1000.0) * n_frag
        burst = s["TX_Tiempo_Burst_s"].mean()
        toa_base.append(toa_util)
        penalty.append(max(burst - toa_util, 0.0))
        pdr.append(s["PDR_pct"].mean())
    totals = [t + p for t, p in zip(toa_base, penalty)]
    phy = _phy_label(cell)
    payload = int(cell["TX_Peso_Comprimido_B"].iloc[0])
    pdr_txt = f"PDR = {np.mean(pdr):.0f} %"

    protocols = ["ARQ\nStop-and-Wait", "MPLR\nRáfaga"]
    fig, ax = plt.subplots(figsize=(6.5, 5.2))
    x     = np.arange(len(protocols))
    width = 0.42

    ax.bar(x, toa_base, width, color=C_BLUE,
           label="Tiempo útil en el aire (ToA)", zorder=3)
    ax.bar(x, penalty, width, bottom=toa_base, color=C_ORANGE,
           label="Sobrecoste de protocolo (ACK/BVACK/timeouts)", zorder=3)

    # Etiquetas dentro de los segmentos
    for i, (t, p) in enumerate(zip(toa_base, penalty)):
        ax.text(x[i], t / 2, f"{t:.2f} s",
                ha="center", va="center",
                color="white", fontsize=10, fontweight="bold")
        if p > 0.3:
            ax.text(x[i], t + p / 2, f"{p:.2f} s",
                    ha="center", va="center",
                    color="white", fontsize=10, fontweight="bold")

    # Total encima de cada barra
    ymax = max(totals)
    for i, tot in enumerate(totals):
        ax.text(x[i], tot + ymax * 0.02, f"Total: {tot:.2f} s",
                ha="center", va="bottom",
                fontsize=10, fontweight="bold", color="#222222")

    # Corchete de comparación entre las dos barras (ARQ vs MPLR)
    y_arq, y_mplr = totals[0], totals[1]
    delta = y_mplr - y_arq
    pct = 100.0 * delta / y_arq if y_arq else 0.0
    x_brc, tick = 1.32, 0.07
    ax.plot([x_brc, x_brc], [y_mplr, y_arq], color=C_GRAY, lw=1.2, clip_on=False)
    ax.plot([x_brc - tick, x_brc], [y_arq, y_arq], color=C_GRAY, lw=1.2, clip_on=False)
    ax.plot([x_brc - tick, x_brc], [y_mplr, y_mplr], color=C_GRAY, lw=1.2, clip_on=False)
    ax.text(x_brc + 0.04, (y_arq + y_mplr) / 2,
            f"{pct:+.1f} %\n({delta:+.2f} s)",
            ha="left", va="center", fontsize=9, color=C_GRAY,
            bbox=dict(boxstyle="round,pad=0.25", facecolor="white",
                      edgecolor="#cccccc", alpha=0.85))

    ax.set_xticks(x)
    ax.set_xticklabels(protocols)
    ax.set_ylabel("Tiempo de transmisión (s)")
    ax.set_title("Comparativa de protocolos ARQ vs MPLR\n"
                 f"{phy} · Payload {payload} B · {pdr_txt}",
                 pad=10)
    ax.set_ylim(0, ymax * 1.25)
    ax.set_xlim(-0.55, 1.8)
    ax.legend(loc="upper right", framealpha=0.9)
    ax.grid(axis="y", linestyle="--", linewidth=0.6, alpha=0.5, zorder=0)
    ax.set_axisbelow(True)

    fig.tight_layout()
    for ext in ("pdf", "png"):
        path = OUT / f"fig_arq_vs_mplr.{ext}"
        fig.savefig(path, format=ext)
        print(f"  Guardado: {path}")
    plt.close(fig)


# ═══════════════════════════════════════════════════════════════════════════════
# FIGURA 2 — Impacto del preprocesamiento ROI (doble eje Y, data-driven)
# ═══════════════════════════════════════════════════════════════════════════════
def fig2_roi_latencia(df: pd.DataFrame):
    base = _filtra(df, **CELDA_ROI)
    full = base[base["Metodo"] == METODO_COMPLETO]
    roi = base[base["Metodo"] == METODO_ROI]
    if full.empty or roi.empty:
        print(f"  [fig2] omitida — faltan datos {METODO_COMPLETO}/{METODO_ROI} "
              f"para {CELDA_ROI}")
        return

    lat_full = full["Latencia_Total_s"].mean()
    lat_roi = roi["Latencia_Total_s"].mean()
    fr_full = int(round(full["Fragmentos_Esperados"].mean()))
    fr_roi = int(round(roi["Fragmentos_Esperados"].mean()))
    b_full = int(full["TX_Peso_Comprimido_B"].mean())
    b_roi = int(roi["TX_Peso_Comprimido_B"].mean())
    speedup = lat_full / lat_roi if lat_roi else float("nan")
    phy = _phy_label(base[base["Protocolo"] == CELDA_ROI["Protocolo"]])

    labels = [f"Imagen completa\n({METODO_COMPLETO.upper()}, {b_full:,} B)".replace(",", " "),
              f"Imagen ROI-HSV\n(Q=30, {b_roi:,} B)".replace(",", " ")]
    latencies = [lat_full, lat_roi]
    frags = [fr_full, fr_roi]

    fig, ax_lat = plt.subplots(figsize=(6.5, 5.2))
    ax_fra = ax_lat.twinx()
    x, w = np.arange(len(labels)), 0.28

    b_lat = ax_lat.bar(x - w / 2 - 0.03, latencies, w,
                       color=C_BLUE, label="Latencia total (s)", zorder=3)
    b_fra = ax_fra.bar(x + w / 2 + 0.03, frags, w,
                       color=C_GREEN, label="N.º de fragmentos", zorder=3)

    for bar, val in zip(b_lat, latencies):
        ax_lat.text(bar.get_x() + bar.get_width() / 2, val + max(latencies) * 0.02,
                    f"{val:.2f} s", ha="center", va="bottom",
                    fontsize=10, fontweight="bold", color=C_BLUE)
    for bar, val in zip(b_fra, frags):
        ax_fra.text(bar.get_x() + bar.get_width() / 2, val + max(frags) * 0.02,
                    str(val), ha="center", va="bottom",
                    fontsize=10, fontweight="bold", color=C_GREEN)

    # Factor de reducción de latencia entre las dos condiciones
    xl = (x[0] - w / 2 - 0.03 + x[1] - w / 2 - 0.03) / 2
    y0, y1 = latencies
    tick = 0.015
    ax_lat.plot([xl - tick, xl + tick], [y0, y0], color=C_GRAY, lw=1.1)
    ax_lat.plot([xl - tick, xl + tick], [y1, y1], color=C_GRAY, lw=1.1)
    ax_lat.plot([xl, xl], [y1, y0], color=C_GRAY, lw=1.1)
    ax_lat.text(xl - 0.19, (y0 + y1) / 2,
                f"{speedup:.1f}×\nmás\nrápido",
                ha="center", va="center", fontsize=9, color=C_GRAY,
                bbox=dict(boxstyle="round,pad=0.25", facecolor="white",
                          edgecolor="#cccccc", alpha=0.85))

    ax_lat.set_ylabel("Latencia total (s)", color=C_BLUE, labelpad=8)
    ax_fra.set_ylabel("Número de fragmentos transmitidos", color=C_GREEN, labelpad=8)
    ax_lat.tick_params(axis="y", labelcolor=C_BLUE)
    ax_fra.tick_params(axis="y", labelcolor=C_GREEN)

    ax_lat.set_xticks(x)
    ax_lat.set_xticklabels(labels)
    ax_lat.set_title("Impacto del preprocesamiento ROI en la transmisión LoRa\n"
                     f"MPLR · {phy} · PDR = {base['PDR_pct'].mean():.0f} %",
                     pad=10)
    ax_lat.set_ylim(0, max(latencies) * 1.25)
    ax_fra.set_ylim(0, max(frags) * 1.30)

    p_lat = mpatches.Patch(color=C_BLUE,  label="Latencia total (s)")
    p_fra = mpatches.Patch(color=C_GREEN, label="N.º de fragmentos")
    ax_lat.legend(handles=[p_lat, p_fra], loc="upper right", framealpha=0.9)
    ax_lat.grid(axis="y", linestyle="--", linewidth=0.6, alpha=0.5, zorder=0)
    ax_lat.set_axisbelow(True)

    fig.tight_layout()
    for ext in ("pdf", "png"):
        path = OUT / f"fig_roi_latencia.{ext}"
        fig.savefig(path, format=ext)
        print(f"  Guardado: {path}")
    plt.close(fig)


# ── Main ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", default=str(HERE / "dataset_maestro_full.csv"))
    args = ap.parse_args()

    df = cargar(Path(args.csv))
    print(f"[load] {args.csv}: {len(df)} filas")

    print("Generando Figura 1: ARQ vs MPLR…")
    fig1_arq_vs_mplr(df)
    print("Generando Figura 2: Impacto ROI…")
    fig2_roi_latencia(df)
    print("\nListo. Copia los PDF a:")
    print("  Plantilla_TTI_UCUE_TESIS/capitulos/figuras/")
    print("y usa en LaTeX:")
    print("  \\includegraphics[width=\\linewidth]{figuras/fig_arq_vs_mplr}")
    print("  \\includegraphics[width=\\linewidth]{figuras/fig_roi_latencia}")
