"""
transmisor_mplr.py
══════════════════════════════════════════════════════════════════════════════
Implementa dos modos de transmisión en ráfaga sin ACK por fragmento:

  blind : Ráfaga ciega (Blind Burst). Envía todos los fragmentos sin esperar
          ningún acuse de recibo. PDR solo medible en el receptor.
          Corresponde a la referencia base de Chen et al. (2019) donde se
          mide el rendimiento sin realimentación.

  mplr  : Multi-Packet LoRa con BVACK (Chen et al., 2019).
          Envía la ráfaga completa y luego espera un acuse de recibo
          vectorial (Bit-Vector ACK). El BVACK contiene un mapa de bits
          que indica qué fragmentos llegaron correctamente, permitiendo
          al transmisor conocer el PDR real del enlace.

Parámetros de capa física (--sf, --bw, --freq) configurables por CLI para
comparación justa bajo idéntica modulación ("peras con peras").

BVACK format: b'BVACK' + img_id(1B) + n_recv(2B BE) + n_total(2B BE)
              + bitvec(ceil(N/8) B)
El receptor envía el BVACK como PULL_RESP; el gateway lo retransmite como
downlink LoRa con ipol=false para que el RFM95W pueda recibirlo.

NOTA adafruit_rfm9x v2.2.x: send() retorna ~10 ms antes del TxDone real.
Se añade un sleep post-send basado en ToA teórico para no solapar tramas.

Uso:
    python transmisor_mplr.py <imagen>
        [--img-id 0] [--freq 904.6] [--sf 8] [--bw 500000] [--mtu 248]
        [--mode blind|mplr] [--bvack-timeout 0]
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
FREQ     = 904.6    # MHz — canal 65 US915, chan_Lora_std del HT-M7603
SF       = 8        # SF8 es el único decodificado por chan_Lora_std en US915
BW       = 500_000  # Hz
CR       = 5        # coding rate 4/5 — valor para adafruit_rfm9x
CR_TOA   = 1        # coding rate para fórmula Semtech AN1200.13: 1=4/5, 2=4/6…
TX_POWER = 14       # dBm — reducido para evitar saturación AGC en campo cercano (override con --tx-power)
MTU      = 248      # payload neto: 248 + 4 (RadioHead) = 252 ≤ 255 (SX1276 max)
PREAMBLE = 8

BVACK_PREFIX = b'BVACK'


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


# ── Parseo del BVACK recibido ─────────────────────────────────────────────────
def parse_bvack(pkt: bytes, img_id: int, total: int):
    """
    Retorna (pdr_pct: float, missing: list[int]) si el paquete es un BVACK
    válido para esta imagen, o None en caso contrario.
    """
    if not pkt or not pkt.startswith(BVACK_PREFIX):
        return None
    try:
        off              = len(BVACK_PREFIX)
        ack_img, n_recv, n_total = struct.unpack(">BHH", pkt[off:off + 5])
        off             += 5
        bvec_len         = math.ceil(n_total / 8)
        bitvec           = pkt[off:off + bvec_len]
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


# ── Ejecución principal ───────────────────────────────────────────────────────
def run(image_path: str, img_id: int, freq_mhz: float,
        sf: int, bw_hz: int, mtu: int, mode: str, bvack_timeout: float,
        tx_power: int = TX_POWER):

    data  = compress_roi_hsv(image_path)
    frags = fragment(data, mtu, img_id)
    rfm   = setup_radio(freq_mhz, sf, bw_hz, tx_power)

    # ToA del fragmento completo (MTU + 4 RadioHead) + 20 % de margen de guardia
    toa_full    = toa_seconds(mtu + 4, sf, bw_hz, cr=CR_TOA, preamble=PREAMBLE)
    wait        = toa_full * 1.20

    proto = "MPLR" if mode == "mplr" else "BLIND_BURST"
    print(f"[{proto}] img_id={img_id}  archivo={image_path}")
    print(f"  comprimido={len(data)}B  fragmentos={len(frags)}"
          f"  MTU={mtu}B  payload_neto={mtu - 5}B/frag")
    print(f"  SF{sf}/BW{bw_hz // 1000}kHz  freq={freq_mhz}MHz  pwr={tx_power}dBm  "
          f"ToA={toa_full*1000:.1f}ms/frag  wait={wait*1000:.0f}ms/frag  "
          )
    if mode == "mplr":
        to = bvack_timeout if bvack_timeout > 0 else "auto"
        print(f"  bvack_timeout={to}s")

    t0 = time.time()
    for i, pkt in enumerate(frags):
        t_tx    = time.time()
        rfm.send(pkt)
        dur     = time.time() - t_tx
        is_last = (i == len(frags) - 1)
        # El guard sleep mantiene separación entre fragmentos para que el gateway
        # no los solape. No se aplica al último fragmento: necesitamos entrar en
        # RX lo antes posible para capturar el BVACK que llega ~150-200 ms después.
        sleep = 0 if is_last else max(wait - dur, 0)
        if sleep > 0:
            time.sleep(sleep)
        print(f"  TX frag {i+1:03d}/{len(frags)}"
              f"  {len(pkt)}B  send={dur*1000:.0f}ms  sleep={sleep*1000:.0f}ms")

    elapsed = time.time() - t0
    print(f"[{proto}] Ráfaga completada en {elapsed:.3f}s"
          f"  ({len(frags)/elapsed:.2f} frags/s)"
          f"  throughput_neto={len(data)/elapsed:.0f} B/s")

    # ── BVACK (solo modo mplr) ────────────────────────────────────────────────
    if mode == "mplr":
        # Pequeño margen para que el SX1276 complete el TxDone del último fragmento
        # (send() retorna ~10 ms antes del TxDone real) antes de entrar en RX.
        time.sleep(0.030)
        # Timeout auto: 50 % del tiempo de ráfaga + 3 s de margen de red
        bto = bvack_timeout if bvack_timeout > 0 else elapsed * 0.5 + 3.0
        print(f"[MPLR] Esperando BVACK (timeout={bto:.1f}s)…")
        pkt_bvack = rfm.receive(timeout=bto)
        if pkt_bvack is not None:
            result = parse_bvack(pkt_bvack, img_id, len(frags))
            if result:
                pdr, missing = result
                print(f"[MPLR] BVACK OK → PDR={pdr:.1f}%  faltantes={missing}")
            else:
                print(f"[MPLR] Paquete recibido pero BVACK inválido"
                      f"  ({pkt_bvack[:16].hex()})")
        else:
            print("[MPLR] Timeout — BVACK no recibido")


# ── Entrada principal ─────────────────────────────────────────────────────────
if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description="Transmisor MPLR / Blind-Burst (Fase 2 - Capa Transporte)")
    p.add_argument("image",
                   help="Ruta a la imagen pre-comprimida (Fase 1)")
    p.add_argument("--img-id",        type=int,   default=0,
                   help="ID de imagen (0-255)")
    p.add_argument("--freq",          type=float, default=FREQ,
                   help="Frecuencia en MHz (default: %(default)s)")
    p.add_argument("--sf",            type=int,   default=SF,
                   help="Spreading Factor 7-12 (default: %(default)s)")
    p.add_argument("--bw",            type=int,   default=BW,
                   help="Ancho de banda en Hz (default: %(default)s)")
    p.add_argument("--mtu",           type=int,   default=MTU,
                   help="MTU payload neto en bytes — debe cumplir MTU+4 ≤ 255"
                        " (default: %(default)s)")
    p.add_argument("--mode",          choices=["blind", "mplr"], default="mplr",
                   help="blind=ráfaga sin ACK; mplr=ráfaga + BVACK al final"
                        " (default: %(default)s)")
    p.add_argument("--bvack-timeout", type=float, default=0.0,
                   help="Timeout BVACK en segundos (0=auto: 50%% del burst + 3s)")
    p.add_argument("--tx-power",     type=int,   default=TX_POWER,
                   help="Potencia TX en dBm, 5-23 (default: %(default)s)")
    args = p.parse_args()

    if args.mtu + 4 > 255:
        p.error(f"MTU {args.mtu} + 4 (RadioHead) = {args.mtu+4} > 255 (límite SX1276)")

    run(args.image, args.img_id, args.freq,
        args.sf, args.bw, args.mtu, args.mode, args.bvack_timeout, args.tx_power)
