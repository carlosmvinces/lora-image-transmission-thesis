"""
transmisor_arq.py
══════════════════════════════════════════════════════════════════════════════
ARQ Stop-and-Wait: espera un ACK individual por fragmento antes de enviar el
siguiente. Retransmite hasta --max-retx veces si no llega el ACK.

El timeout de ACK se calcula dinámicamente a partir del ToA del fragmento
transmitido más el ToA estimado del ACK downlink, más un margen de
procesamiento gateway+PC. Esto evita timeouts fijos que sobreestiman o
subestiman el retardo real del canal físico.

  timeout_ACK(pkt) = (ToA_UL(pkt) + ToA_DL(ACK) + proc_margin) × 2

El factor ×2 absorbe asimetrías del hardware y latencia UDP del gateway.

Parámetros de capa física (--sf, --bw, --freq) configurables por CLI para
comparación justa bajo idéntica modulación con MPLR ("peras con peras").

ACK format (downlink desde receptor_pc.py vía PULL_RESP):
  [0xFF,0xFF,0x00,0x00] + b'ACK' + img_id(1B BE) + seq_num(2B BE)
  La librería adafruit_rfm9x strippea los 4 bytes RadioHead → pkt = b'ACK'…

Uso:
    python transmisor_arq.py <imagen>
        [--img-id 0] [--freq 904.3] [--sf 9] [--bw 125000] [--mtu 111]
        [--max-retx 3]
"""

import time
import math
import struct
import argparse
import board
import busio
import digitalio
import adafruit_rfm9x

from fragmentador import compress_roi_hsv, fragment

# ── Defaults de capa física ───────────────────────────────────────────────────
FREQ     = 904.3    # MHz — canal 10 US915 (125 kHz BW, canales 8-15)
SF       = 9
BW       = 125_000  # Hz
CR       = 5        # coding rate 4/5 — valor para adafruit_rfm9x
CR_TOA   = 1        # coding rate para fórmula Semtech AN1200.13: 1=4/5, 2=4/6…
TX_POWER = 14       # dBm (override con --tx-power)
MTU      = 111      # payload neto: 111 + 4 (RadioHead) = 115 ≤ 255 (SX1276 max)
PREAMBLE = 8

ACK_PREFIX    = b'ACK'
# Tamaño en el aire del ACK downlink: 4 (RadioHead) + 3 (b'ACK') + 1 + 2 = 10 B
ACK_AIRSIZE_B = 10
PROC_MARGIN_S = 0.40   # 400 ms: gateway scheduling + UDP RTT + demodulación


# ── Time-on-Air (Semtech AN1200.13) ──────────────────────────────────────────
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
    """
    Timeout físicamente justificado para esperar el ACK de un fragmento:
      t = (ToA_UL(pkt) + ToA_DL(ACK) + proc_margin) × 2
    pkt_bytes incluye los 4 bytes del RadioHead prepend que ya transmite
    adafruit_rfm9x implícitamente.
    """
    toa_ul = toa_seconds(pkt_bytes, sf, bw_hz, cr=CR_TOA, preamble=PREAMBLE)
    toa_dl = toa_seconds(ACK_AIRSIZE_B, sf, bw_hz, cr=CR_TOA, preamble=PREAMBLE)
    return (toa_ul + toa_dl + PROC_MARGIN_S) * 2


# ── Configuración del radio ───────────────────────────────────────────────────
def setup_radio(freq_mhz: float, sf: int, bw_hz: int,
                tx_power: int = TX_POWER) -> adafruit_rfm9x.RFM9x:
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
    rfm._write_u8(0x39, 0x34)  # sync word LoRaWAN público; gateway HT-M7603 espera 0x34
    return rfm


# ── Validación de ACK ─────────────────────────────────────────────────────────
def is_ack(pkt: bytes, img_id: int, seq_num: int) -> bool:
    """
    La librería adafruit_rfm9x, al recibir con with_header=False (default),
    ya strippea los 4 bytes RadioHead → pkt comienza con b'ACK'.
    """
    if pkt is None or len(pkt) < 6:
        return False
    if not pkt.startswith(ACK_PREFIX):
        return False
    try:
        ack_img, ack_seq = struct.unpack(">BH", pkt[3:6])
    except struct.error:
        return False
    return ack_img == (img_id & 0xFF) and ack_seq == seq_num


# ── Ejecución principal ───────────────────────────────────────────────────────
def run(image_path: str, img_id: int, freq_mhz: float,
        sf: int, bw_hz: int, mtu: int, max_retx: int,
        tx_power: int = TX_POWER):

    data  = compress_roi_hsv(image_path)
    frags = fragment(data, mtu, img_id)
    rfm   = setup_radio(freq_mhz, sf, bw_hz, tx_power)

    # Timeout de referencia para el fragmento más grande (MTU + 4 RadioHead)
    toa_ref = toa_seconds(mtu + 4, sf, bw_hz, cr=CR_TOA, preamble=PREAMBLE)
    tmo_ref = dynamic_timeout(mtu + 4, sf, bw_hz)

    total_retx    = 0
    skipped_frags = 0
    t0 = time.time()

    print(f"[ARQ] img_id={img_id}  archivo={image_path}")
    print(f"  comprimido={len(data)}B  fragmentos={len(frags)}"
          f"  MTU={mtu}B  payload_neto={mtu - 5}B/frag")
    print(f"  SF{sf}/BW{bw_hz // 1000}kHz  freq={freq_mhz}MHz  pwr={tx_power}dBm"
          f"  ToA={toa_ref*1000:.1f}ms/frag  timeout_ref={tmo_ref*1000:.0f}ms"
          f"  max_retx={max_retx}")

    for i, pkt in enumerate(frags):
        # Timeout específico al tamaño real de este fragmento (el último puede ser menor)
        pkt_timeout = dynamic_timeout(len(pkt) + 4, sf, bw_hz)

        retx = 0
        sent = False
        while retx <= max_retx:
            rfm.send(pkt)
            label = "TX " if retx == 0 else f"RTX{retx}"
            print(f"  [{label}] frag {i+1:03d}/{len(frags)}"
                  f"  {len(pkt)}B  timeout={pkt_timeout*1000:.0f}ms",
                  end="  ", flush=True)
            ack = rfm.receive(timeout=pkt_timeout)
            if is_ack(ack, img_id, i):
                print("→ ACK ✓")
                sent = True
                break
            retx      += 1
            total_retx += 1
            print(f"→ timeout/inválido (retx_total={total_retx})")

        if not sent:
            print(f"  [SKIP] frag {i+1:03d}  (max_retx={max_retx} alcanzado)")
            skipped_frags += 1

    elapsed = time.time() - t0
    pdr     = (len(frags) - skipped_frags) / len(frags) * 100

    print(f"\n[ARQ] Completado en {elapsed:.3f}s")
    print(f"  PDR={pdr:.1f}%  retransmisiones_total={total_retx}"
          f"  frags_skipped={skipped_frags}")


# ── Entrada principal ─────────────────────────────────────────────────────────
if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description="Transmisor ARQ Stop-and-Wait (Fase 2 - Capa Transporte)")
    p.add_argument("image",
                   help="Ruta a la imagen pre-comprimida (Fase 1)")
    p.add_argument("--img-id",   type=int,   default=0,
                   help="ID de imagen (0-255)")
    p.add_argument("--freq",     type=float, default=FREQ,
                   help="Frecuencia en MHz (default: %(default)s)")
    p.add_argument("--sf",       type=int,   default=SF,
                   help="Spreading Factor 7-12 (default: %(default)s)")
    p.add_argument("--bw",       type=int,   default=BW,
                   help="Ancho de banda en Hz (default: %(default)s)")
    p.add_argument("--mtu",      type=int,   default=MTU,
                   help="MTU payload neto en bytes — debe cumplir MTU+4 ≤ 255"
                        " (default: %(default)s)")
    p.add_argument("--max-retx", type=int,   default=3,
                   help="Máximo de retransmisiones por fragmento (default: %(default)s)")
    p.add_argument("--tx-power", type=int,   default=TX_POWER,
                   help="Potencia TX en dBm, 5-23 (default: %(default)s)")
    args = p.parse_args()

    if args.mtu + 4 > 255:
        p.error(f"MTU {args.mtu} + 4 (RadioHead) = {args.mtu+4} > 255 (límite SX1276)")

    run(args.image, args.img_id, args.freq,
        args.sf, args.bw, args.mtu, args.max_retx, args.tx_power)
