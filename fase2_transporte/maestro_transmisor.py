"""
maestro_transmisor.py   (corre en la Raspberry Pi)
══════════════════════════════════════════════════════════════════════════════
Orquestador de la campaña estadística de la Fase 2 (Capa de Transporte).

En UNA sola ejecución transmite la MISMA imagen N veces por protocolo, de forma
INTERCALADA, para construir una validación estadística pareada:

    nº 1 → MPLR   nº 2 → ARQ   nº 3 → MPLR   nº 4 → ARQ   …   nº 60 → ARQ
    (con --iteraciones 30 → 60 ráfagas: 30 MPLR + 30 ARQ)

────────────────────────────────────────────────────────────────────────────────
COMPARACIÓN JUSTA ("peras con peras")
────────────────────────────────────────────────────────────────────────────────
Ambos protocolos comparten EXACTAMENTE la misma capa física dentro de un mismo
"modo de distancia". Solo cambia la lógica de transporte (ráfaga+BVACK vs
Stop-and-Wait+ACK). Dos modos disponibles:

    corta : SF8  / 500 kHz / 904.6 MHz (ch 65, chan_Lora_std)  MTU 248 B
    media : SF10 / 125 kHz / 904.3 MHz (ch 10, chan_multiSF)   MTU 111 B

(El MTU se ajusta a cada modo; ambos protocolos usan el mismo MTU dentro del modo.)

────────────────────────────────────────────────────────────────────────────────
DIFERENCIACIÓN DE PROTOCOLO EN EL RECEPTOR
────────────────────────────────────────────────────────────────────────────────
Como ambos protocolos van por el MISMO canal, el receptor ya no puede
distinguirlos por SF/BW. Se codifica el protocolo en el BIT ALTO del img_id
(byte que ya existe en el header de 5 B del fragmentador, sin cambiar el formato):

    MPLR : img_id =        iteración   (0x00 … 0x1D para 30 iteraciones)
    ARQ  : img_id = 0x80 | iteración   (0x80 … 0x9D)

Así cada ráfaga tiene un img_id único (el receptor no las confunde como
duplicados) y el protocolo es recuperable como  (img_id & 0x80).

────────────────────────────────────────────────────────────────────────────────
MÉTRICAS — CSV DEL TRANSMISOR (este script)
────────────────────────────────────────────────────────────────────────────────
Aquí se registran únicamente las métricas capturables en el TX (las del enlace
—RSSI/SNR/PDR real/latencia— las captura maestro_receptor.py en su propio CSV):

  Timestamp, Modo_Distancia, Iteracion, Indice_Global, Protocolo, img_id,
  Archivo, Peso_Comprimido_B, N_Fragmentos, MTU_B, Payload_Neto_B,
  SF, BW_kHz, Freq_MHz, TX_Power_dBm, ToA_Teorico_ms_frag,
  Tiempo_Burst_s, Throughput_Bps,
  Retransmisiones_Total, Frags_Skipped,          (ARQ)
  PDR_TX_pct,                                    (ARQ: (N-skip)/N | MPLR: del BVACK)
  BVACK_Recibido, N_Faltantes_BVACK, Faltantes_BVACK   (MPLR)

Uso:
    python maestro_transmisor.py <imagen> [--modo-distancia corta|media]
        [--iteraciones 30] [--orden mplr-first|arq-first]
        [--sf S] [--bw HZ] [--freq MHz] [--mtu B] [--tx-power dBm]
        [--max-retx 3] [--bvack-timeout 0] [--gap 2.0]
        [--out-dir resultados_fase2] [--csv ruta.csv]
"""

import time
import math
import struct
import argparse
import os
import csv
import datetime

import board
import busio
import digitalio
import adafruit_rfm9x

from fragmentador import compress_roi_hsv, fragment

# ── Constantes de capa física (comunes a ambos protocolos) ────────────────────
CR        = 5      # coding rate 4/5 para adafruit_rfm9x
CR_TOA    = 1      # coding rate para fórmula Semtech AN1200.13 (1=4/5)
PREAMBLE  = 8
TX_POWER  = 14     # dBm

BVACK_PREFIX  = b'BVACK'
ACK_PREFIX    = b'ACK'
ACK_AIRSIZE_B = 10     # RadioHead(4) + b'ACK'(3) + img_id(1) + seq(2)
PROC_MARGIN_S = 0.40   # margen gateway scheduling + UDP RTT + demodulación

PROTO_BIT = 0x80       # bit alto del img_id: 0=MPLR, 1=ARQ

# Modos de distancia: ambos protocolos comparten esta capa física dentro del modo.
#   corta: validado a 260 m (SF8/500kHz/MTU248, ToA≈174 ms/frag).
#   media: validado a 2,5 km (SF10/125kHz/MTU111 → 115 B en aire, ToA≈1149 ms/frag).
#          Confirmado en reporte_pruebas_transmision.tex: el conteo de fragmentos
#          (CI2 ROI-HSV = 25) coincide con MTU=111 (no 115), y la ToA 1149 ms < 2 s
#          del xmit_timeout de adafruit_rfm9x. El gateway decodifica SF10/BW125 OK.
MODOS = {
    "corta": dict(freq=904.6, sf=8,  bw=500_000, mtu=248),
    "media": dict(freq=904.3, sf=10, bw=125_000, mtu=111),
}


# ── Time-on-Air (Semtech AN1200.13) ───────────────────────────────────────────
def toa_seconds(payload_bytes: int, sf: int, bw_hz: int,
                cr: int = 1, preamble: int = 8, crc: bool = True) -> float:
    ldr   = (sf >= 11 and bw_hz <= 125_000)
    t_sym = (2 ** sf) / bw_hz
    t_pre = (preamble + 4.25) * t_sym
    num   = 8 * payload_bytes - 4 * sf + 28 + 16 * int(crc)
    den   = 4 * (sf - 2 * int(ldr))
    n_sym = 8 + max(math.ceil(num / den) * (cr + 4), 0)
    return t_pre + n_sym * t_sym


def dynamic_timeout(pkt_bytes: int, sf: int, bw_hz: int) -> float:
    """Timeout ARQ físicamente justificado: (ToA_UL + ToA_DL_ACK + margen)×2."""
    toa_ul = toa_seconds(pkt_bytes, sf, bw_hz, cr=CR_TOA, preamble=PREAMBLE)
    toa_dl = toa_seconds(ACK_AIRSIZE_B, sf, bw_hz, cr=CR_TOA, preamble=PREAMBLE)
    return (toa_ul + toa_dl + PROC_MARGIN_S) * 2


# ── Configuración del radio (una sola vez; ambos protocolos comparten params) ──
def setup_radio(freq_mhz: float, sf: int, bw_hz: int,
                tx_power: int) -> adafruit_rfm9x.RFM9x:
    spi   = busio.SPI(board.SCK, MOSI=board.MOSI, MISO=board.MISO)
    cs    = digitalio.DigitalInOut(board.CE1)
    reset = digitalio.DigitalInOut(board.D25)
    rfm   = adafruit_rfm9x.RFM9x(spi, cs, reset, freq_mhz)
    rfm.tx_power         = tx_power
    rfm.spreading_factor = sf
    rfm.signal_bandwidth = bw_hz
    rfm.coding_rate      = CR
    rfm.preamble_length  = PREAMBLE
    rfm.enable_crc       = True
    rfm._write_u8(0x39, 0x34)  # sync word LoRaWAN público; el HT-M7603 espera 0x34
    return rfm


# ── Parseo del BVACK (MPLR) ───────────────────────────────────────────────────
def parse_bvack(pkt: bytes, img_id: int, total: int):
    """Retorna (pdr_pct, missing:list) si es un BVACK válido para esta imagen."""
    if not pkt or not pkt.startswith(BVACK_PREFIX):
        return None
    try:
        off = len(BVACK_PREFIX)
        ack_img, n_recv, n_total = struct.unpack(">BHH", pkt[off:off + 5])
        off += 5
        bvec_len = math.ceil(n_total / 8)
        bitvec   = pkt[off:off + bvec_len]
    except Exception:
        return None
    if ack_img != (img_id & 0xFF) or n_total != total:
        return None
    received = {
        byte_i * 8 + bit_i
        for byte_i, byte_val in enumerate(bitvec)
        for bit_i in range(8)
        if byte_i * 8 + bit_i < total and (byte_val >> bit_i) & 1
    }
    missing = [i for i in range(total) if i not in received]
    return len(received) / total * 100, missing


# ── Validación de ACK (ARQ) ───────────────────────────────────────────────────
def is_ack(pkt: bytes, img_id: int, seq_num: int) -> bool:
    if pkt is None or len(pkt) < 6 or not pkt.startswith(ACK_PREFIX):
        return False
    try:
        ack_img, ack_seq = struct.unpack(">BH", pkt[3:6])
    except struct.error:
        return False
    return ack_img == (img_id & 0xFF) and ack_seq == seq_num


# ── Ráfaga MPLR (Blind Burst + BVACK + retransmisión selectiva) ───────────────
def burst_mplr(rfm, frags, data_len, img_id, sf, bw_hz, mtu,
               bvack_timeout, max_rounds):
    """
    MPLR con retransmisión dirigida por BVACK (Chen et al., 2019):

      ronda 0 : ráfaga ciega de TODOS los fragmentos.
      ronda k : tras leer el BVACK, retransmite SOLO los fragmentos que el
                bit-vector marca como faltantes.

    Se repite hasta que el BVACK no reporte faltantes (imagen completa) o se
    agoten 'max_rounds' rondas de retransmisión. Los fragmentos enviados en
    rondas ≥1 se contabilizan como retransmisiones (métrica comparable con ARQ).
    """
    toa_full = toa_seconds(mtu + 4, sf, bw_hz, cr=CR_TOA, preamble=PREAMBLE)
    wait     = toa_full * 1.20
    total    = len(frags)
    # Timeout de espera del BVACK: silencio que el RX necesita para cerrar la
    # ráfaga (ToA×1.2 + 2 s, mín 3 s) + ToA del downlink BVACK + RTT de red.
    auto_bto = max(toa_seconds(252, sf, bw_hz) * 1.20 + 2.0, 3.0) + 3.0

    pending    = list(range(total))   # índices a (re)transmitir en la ronda actual
    total_retx = 0
    round_idx  = 0
    pdr, missing, got = None, list(range(total)), False

    t0 = time.time()
    while True:
        # ── Transmitir la ronda actual (ráfaga ciega de los 'pending') ─────────
        for j, idx in enumerate(pending):
            pkt  = frags[idx]
            t_tx = time.time()
            rfm.send(pkt)
            dur  = time.time() - t_tx
            is_last = (j == len(pending) - 1)
            sleep   = 0 if is_last else max(wait - dur, 0)
            if sleep > 0:
                time.sleep(sleep)
        if round_idx >= 1:
            total_retx += len(pending)   # las rondas ≥1 son retransmisiones

        # ── Esperar BVACK ──────────────────────────────────────────────────────
        time.sleep(0.030)   # cierre del TxDone del último frag antes de entrar a RX
        bto = bvack_timeout if bvack_timeout > 0 else auto_bto
        pkt_bvack = rfm.receive(timeout=bto)
        round_idx += 1

        if pkt_bvack is None:
            break                      # sin BVACK no se sabe qué retransmitir
        res = parse_bvack(pkt_bvack, img_id, total)
        if res is None:
            break                      # BVACK inválido
        pdr, missing = res
        got = True

        if not missing:
            break                      # imagen completa
        if round_idx > max_rounds:
            break                      # agotadas las rondas de retransmisión
        pending = missing              # siguiente ronda: solo los faltantes

    elapsed = time.time() - t0
    return dict(t_burst=elapsed, toa=toa_full, n_frags=total,
                throughput=data_len / elapsed if elapsed > 0 else 0,
                retx=total_retx, skipped=(len(missing) if got else ""),
                rounds=round_idx, pdr=pdr, bvack=got,
                n_missing=(len(missing) if got else ""),
                missing=(missing if got else ""))


# ── Ráfaga ARQ (Stop-and-Wait con ACK por fragmento) ──────────────────────────
def burst_arq(rfm, frags, data_len, img_id, sf, bw_hz, mtu, max_retx):
    toa_ref = toa_seconds(mtu + 4, sf, bw_hz, cr=CR_TOA, preamble=PREAMBLE)
    total_retx = 0
    skipped    = 0

    t0 = time.time()
    for i, pkt in enumerate(frags):
        pkt_timeout = dynamic_timeout(len(pkt) + 4, sf, bw_hz)
        retx, sent = 0, False
        while retx <= max_retx:
            rfm.send(pkt)
            ack = rfm.receive(timeout=pkt_timeout)
            if is_ack(ack, img_id, i):
                sent = True
                break
            retx       += 1
            total_retx += 1
        if not sent:
            skipped += 1
    elapsed = time.time() - t0
    pdr = (len(frags) - skipped) / len(frags) * 100

    return dict(t_burst=elapsed, toa=toa_ref, n_frags=len(frags),
                throughput=data_len / elapsed if elapsed > 0 else 0,
                retx=total_retx, skipped=skipped, pdr=pdr,
                bvack="", n_missing="", missing="")


# ── Campos del CSV (transmisor) ───────────────────────────────────────────────
CSV_FIELDS = [
    "Timestamp", "Modo_Distancia", "Iteracion", "Indice_Global", "Protocolo",
    "img_id", "Archivo", "Peso_Comprimido_B", "N_Fragmentos", "MTU_B",
    "Payload_Neto_B", "SF", "BW_kHz", "Freq_MHz", "TX_Power_dBm",
    "ToA_Teorico_ms_frag", "Tiempo_Burst_s", "Throughput_Bps",
    "Retransmisiones_Total", "Frags_Skipped", "Rondas_TX", "PDR_TX_pct",
    "BVACK_Recibido", "N_Faltantes_BVACK", "Faltantes_BVACK",
]


# ── Ejecución principal ───────────────────────────────────────────────────────
def run(args):
    cfg = dict(MODOS[args.modo_distancia])
    # Overrides explícitos de CLI (None = usar el del modo)
    if args.sf       is not None: cfg["sf"]   = args.sf
    if args.bw       is not None: cfg["bw"]   = args.bw
    if args.freq     is not None: cfg["freq"] = args.freq
    if args.mtu      is not None: cfg["mtu"]  = args.mtu
    sf, bw, freq, mtu = cfg["sf"], cfg["bw"], cfg["freq"], cfg["mtu"]

    if mtu + 4 > 255:
        raise SystemExit(f"MTU {mtu} + 4 (RadioHead) = {mtu+4} > 255 (límite SX1276)")
    if args.iteraciones > 0x7F:
        raise SystemExit(f"--iteraciones {args.iteraciones} > 127 "
                         f"(no cabe en 7 bits del img_id)")

    # La imagen y su fragmentación son idénticas para ambos protocolos (mismo MTU).
    # El nº de fragmentos no depende del img_id, solo del tamaño y el MTU.
    data    = compress_roi_hsv(args.image)
    n_frags = len(fragment(data, mtu, 0))

    rfm = setup_radio(freq, sf, bw, args.tx_power)

    os.makedirs(args.out_dir, exist_ok=True)
    ts_tag   = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    img_tag  = os.path.splitext(os.path.basename(args.image))[0]
    csv_path = args.csv or os.path.join(
        args.out_dir, f"tx_{args.modo_distancia}_{img_tag}_{ts_tag}.csv")

    orden = ["MPLR", "ARQ"] if args.orden == "mplr-first" else ["ARQ", "MPLR"]

    print("═" * 78)
    print(f"  CAMPAÑA FASE 2 — TRANSMISOR")
    print(f"  Imagen           : {args.image}  ({len(data)} B comprimidos)")
    print(f"  Modo distancia   : {args.modo_distancia}  →  "
          f"SF{sf} / BW{bw//1000}kHz / {freq} MHz / MTU {mtu}B")
    print(f"  Fragmentos/ráfaga: {n_frags}  (payload neto {mtu-5} B/frag)")
    print(f"  Iteraciones      : {args.iteraciones} por protocolo  "
          f"→  {2*args.iteraciones} ráfagas totales ({orden[0]} primero)")
    print(f"  TX power         : {args.tx_power} dBm   gap inter-ráfaga: {args.gap}s")
    print(f"  Retransmisión    : ARQ max_retx={args.max_retx}  "
          f"MPLR max_rondas={args.max_rondas}")
    print(f"  CSV salida       : {csv_path}")
    print("═" * 78)

    with open(csv_path, "w", newline="", encoding="utf-8") as fcsv:
        writer = csv.DictWriter(fcsv, fieldnames=CSV_FIELDS)
        writer.writeheader()
        fcsv.flush()

        global_idx = 0
        for it in range(args.iteraciones):
            for proto in orden:
                global_idx += 1
                # img_id codifica (protocolo, iteración): bit alto = protocolo
                img_id = (it & 0x7F) | (PROTO_BIT if proto == "ARQ" else 0)

                # Re-fragmentar con el img_id correcto de esta ráfaga
                frags = fragment(data, mtu, img_id)

                print(f"\n[{global_idx:02d}/{2*args.iteraciones}] {proto}  "
                      f"iter={it+1:02d}  img_id={img_id} (0x{img_id:02X})  "
                      f"frags={len(frags)}")

                if proto == "MPLR":
                    r = burst_mplr(rfm, frags, len(data), img_id,
                                   sf, bw, mtu, args.bvack_timeout, args.max_rondas)
                    if r["bvack"]:
                        print(f"    → {r['t_burst']:.2f}s  rondas={r['rounds']}  "
                              f"retx={r['retx']}  PDR={r['pdr']:.1f}%  "
                              f"faltantes={r['n_missing']}")
                    else:
                        print(f"    → {r['t_burst']:.2f}s  rondas={r['rounds']}  "
                              f"retx={r['retx']}  BVACK NO recibido (timeout)")
                else:
                    r = burst_arq(rfm, frags, len(data), img_id,
                                  sf, bw, mtu, args.max_retx)
                    print(f"    → {r['t_burst']:.2f}s  PDR_TX={r['pdr']:.1f}%  "
                          f"retx={r['retx']}  skipped={r['skipped']}")

                row = {
                    "Timestamp":            datetime.datetime.now().isoformat(timespec="seconds"),
                    "Modo_Distancia":       args.modo_distancia,
                    "Iteracion":            it + 1,
                    "Indice_Global":        global_idx,
                    "Protocolo":            proto,
                    "img_id":               img_id,
                    "Archivo":              os.path.basename(args.image),
                    "Peso_Comprimido_B":    len(data),
                    "N_Fragmentos":         r["n_frags"],
                    "MTU_B":                mtu,
                    "Payload_Neto_B":       mtu - 5,
                    "SF":                   sf,
                    "BW_kHz":               bw // 1000,
                    "Freq_MHz":             freq,
                    "TX_Power_dBm":         args.tx_power,
                    "ToA_Teorico_ms_frag":  round(r["toa"] * 1000, 2),
                    "Tiempo_Burst_s":       round(r["t_burst"], 4),
                    "Throughput_Bps":       round(r["throughput"], 1),
                    "Retransmisiones_Total": r["retx"],
                    "Frags_Skipped":        r["skipped"],
                    "Rondas_TX":            r.get("rounds", ""),
                    "PDR_TX_pct":           round(r["pdr"], 2) if r["pdr"] not in ("", None) else "",
                    "BVACK_Recibido":       (1 if r["bvack"] else 0) if proto == "MPLR" else "",
                    "N_Faltantes_BVACK":    r["n_missing"],
                    "Faltantes_BVACK":      (";".join(map(str, r["missing"]))
                                             if isinstance(r["missing"], list) else ""),
                }
                writer.writerow(row)
                fcsv.flush()

                if args.gap > 0:
                    time.sleep(args.gap)

    print("\n" + "═" * 78)
    print(f"  Campaña completada: {global_idx} ráfagas.  CSV → {csv_path}")
    print("═" * 78)


# ── Entrada principal ─────────────────────────────────────────────────────────
if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description="Maestro Transmisor — campaña intercalada MPLR/ARQ (Fase 2)")
    p.add_argument("image", help="Ruta a la imagen pre-comprimida (Fase 1)")
    p.add_argument("--modo-distancia", choices=list(MODOS), default="corta",
                   help="corta=SF8/500kHz, media=SF10/125kHz (default: %(default)s)")
    p.add_argument("--iteraciones", type=int, default=30,
                   help="Repeticiones POR protocolo (default: %(default)s → 60 ráfagas)")
    p.add_argument("--orden", choices=["mplr-first", "arq-first"],
                   default="mplr-first",
                   help="Cuál protocolo abre cada par intercalado (default: %(default)s)")
    p.add_argument("--sf",   type=int,   default=None, help="Override SF del modo")
    p.add_argument("--bw",   type=int,   default=None, help="Override BW (Hz) del modo")
    p.add_argument("--freq", type=float, default=None, help="Override frecuencia (MHz)")
    p.add_argument("--mtu",  type=int,   default=None, help="Override MTU (MTU+4 ≤ 255)")
    p.add_argument("--tx-power", type=int, default=TX_POWER,
                   help="Potencia TX dBm 5-23 (default: %(default)s)")
    p.add_argument("--max-retx", type=int, default=3,
                   help="Máx retransmisiones por fragmento (ARQ, default: %(default)s)")
    p.add_argument("--max-rondas", type=int, default=3,
                   help="Máx rondas de retransmisión selectiva (MPLR, default: %(default)s)")
    p.add_argument("--bvack-timeout", type=float, default=0.0,
                   help="Timeout BVACK s (MPLR, 0=auto)")
    p.add_argument("--gap", type=float, default=2.0,
                   help="Pausa entre ráfagas en s, deja al RX finalizar (default: %(default)s)")
    p.add_argument("--out-dir", default="resultados_fase2",
                   help="Directorio de salida del CSV")
    p.add_argument("--csv", default=None, help="Ruta explícita del CSV (opcional)")
    args = p.parse_args()
    run(args)
