"""
receptor_pc.py
══════════════════════════════════════════════════════════════════════════════
Receptor PC — Fase 2, Capa de Transporte.

Escucha el UDP Semtech Packet Forwarder del Heltec HT-M7603 y gestiona
los fragmentos LoRa según el protocolo activo:

  blind : Solo recibe y reensambla. Sin ningún acuse de recibo.
          PDR medido exclusivamente en el receptor.

  mplr  : Recibe ráfaga; al detectar su fin (imagen completa o timeout sin
          nuevos fragmentos), envía un BVACK (Bit-Vector ACK) via PULL_RESP.
          El gateway lo retransmite como downlink LoRa hacia el nodo Pi.
          BVACK = b'BVACK' + img_id(1B) + n_recv(2B) + n_total(2B)
                  + bitvec(ceil(N/8) B)

  arq   : Por cada fragmento nuevo recibido envía inmediatamente un ACK
          via PULL_RESP. El Pi espera este ACK antes de enviar el siguiente.
          ACK = b'ACK' + img_id(1B) + seq_num(2B BE)

Todos los downlinks se prefijan con el header RadioHead [0xFF,0xFF,0x00,0x00]
para que adafruit_rfm9x en el Pi los acepte y extraiga el payload neto.

SF y BW se leen del campo "datr" de cada rxpk (ej. "SF8BW500") para calcular
ToA de forma autónoma sin parámetros CLI adicionales.

CSV de salida (una fila por imagen finalizada):
  Protocolo, img_id, SF, BW_kHz, MTU_canal_B, Payload_Total_B,
  Fragmentos_Enviados, Fragmentos_Recibidos, PDR_pct,
  Retransmisiones_est, Latencia_Total_s, ToA_ms_frag,
  Overhead_pct, RSSI_avg_dBm, SNR_avg_dB

  MTU_canal_B  = datos_frag + 5B (header fragmentador) + 4B (RadioHead adafruit)
  Overhead_pct = (9B × N_frags) / bytes_totales_canal × 100

Uso:
    python receptor_pc.py --mode mplr|arq|blind
        [--port 1700] [--out-dir resultados_fase2] [--burst-timeout 3.0]
"""

import socket
import struct
import json
import base64
import argparse
import datetime
import os
import csv
import time
import math
import re

from fragmentador import parse_header, HEADER_SIZE

# ── Constantes Semtech UDP PF ─────────────────────────────────────────────────
PROTOCOL_VERSION = 0x02
PUSH_DATA = 0x00; PUSH_ACK = 0x01; PULL_DATA = 0x02
PULL_ACK  = 0x04; PULL_RESP = 0x03; TX_ACK   = 0x05

# Header RadioHead broadcast que adafruit_rfm9x antepone en TX
# y que espera ver en el primer byte de los paquetes RX para aceptarlos.
RADIOHEAD_BCAST = bytes([0xFF, 0xFF, 0x00, 0x00])

BVACK_PREFIX = b'BVACK'
ACK_PREFIX   = b'ACK'


# ── Utilidades ────────────────────────────────────────────────────────────────
def ts() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]


def toa_seconds(payload_bytes: int, sf: int, bw_hz: int,
                cr: int = 1, preamble: int = 8, crc: bool = True) -> float:
    """Semtech AN1200.13."""
    if sf <= 0 or bw_hz <= 0:
        return 0.0
    ldr   = (sf >= 11 and bw_hz <= 125_000)
    t_sym = (2 ** sf) / bw_hz
    t_pre = (preamble + 4.25) * t_sym
    num   = 8 * payload_bytes - 4 * sf + 28 + 16 * int(crc)
    den   = 4 * (sf - 2 * int(ldr))
    n_sym = 8 + max(math.ceil(num / den) * (cr + 4), 0)
    return t_pre + n_sym * t_sym


def parse_datr(datr: str):
    """'SF8BW500' → (8, 500_000).  Retorna (None, None) si no parseable."""
    m = re.match(r'SF(\d+)BW(\d+)', datr or "")
    if m:
        return int(m.group(1)), int(m.group(2)) * 1000
    return None, None


def make_proto_ack(token: bytes, ack_type: int) -> bytes:
    """ACK de protocolo Semtech (PUSH_ACK o PULL_ACK)."""
    return bytes([PROTOCOL_VERSION]) + token + bytes([ack_type])


def make_pull_resp(token: bytes, dl_payload: bytes, rxpk: dict) -> bytes:
    """
    PULL_RESP con downlink inmediato.
    dl_payload YA incluye el header RadioHead para que adafruit acepte el pkt.
    ipol=false → IQ no invertido → RFM95W lo recibe sin configuración extra.
    freq y datr se copian del rxpk recibido para asegurar mismo canal.
    """
    txpk = {
        "imme": True,
        "freq": rxpk.get("freq", 904.6),
        "rfch": 0,
        "powe": 20,
        "modu": "LORA",
        "datr": rxpk.get("datr", "SF9BW125"),
        "codr": "4/5",
        "ipol": False,
        "size": len(dl_payload),
        "data": base64.b64encode(dl_payload).decode(),
    }
    body = json.dumps({"txpk": txpk}).encode()
    return bytes([PROTOCOL_VERSION]) + token + bytes([PULL_RESP]) + body


# ── Constructor de BVACK ──────────────────────────────────────────────────────
def build_bvack(img_id: int, received_seqs: set, total_frags: int) -> bytes:
    """
    BVACK payload (sin RadioHead):
      b'BVACK' + img_id(1B) + n_recv(2B BE) + n_total(2B BE) + bitvec(ceil(N/8) B)
    Bit k del bitvec = 1 si el fragmento k fue recibido.
    """
    bvec_len = math.ceil(total_frags / 8)
    bitvec   = bytearray(bvec_len)
    for seq in received_seqs:
        if 0 <= seq < total_frags:
            bitvec[seq // 8] |= (1 << (seq % 8))
    return (BVACK_PREFIX
            + struct.pack(">BHH", img_id & 0xFF, len(received_seqs), total_frags)
            + bytes(bitvec))


# ── Reensamblador de imágenes ─────────────────────────────────────────────────
class ImageReassembler:
    def __init__(self):
        self.buffers   = {}   # img_id → {seq: data_bytes}
        self.totals    = {}   # img_id → total_frags
        self.t_first   = {}   # img_id → timestamp primer fragmento
        self.t_last    = {}   # img_id → timestamp último fragmento
        self.seen      = {}   # img_id → set de seq recibidos (incluye dups)
        self.rssi_log  = {}   # img_id → [rssi, …]
        self.snr_log   = {}   # img_id → [snr, …]
        self.sf_bw     = {}   # img_id → (sf, bw_hz) del primer frag
        self.last_rxpk = {}   # img_id → último rxpk dict (para BVACK/ACK)

    def add(self, img_id: int, seq: int, total: int, payload: bytes,
            rssi, snr, sf: int, bw_hz: int, rxpk: dict) -> bool:
        """Agrega fragmento. Retorna True si es la primera vez que se recibe seq."""
        if img_id not in self.buffers:
            self.buffers[img_id]  = {}
            self.totals[img_id]   = total
            self.t_first[img_id]  = time.time()
            self.seen[img_id]     = set()
            self.rssi_log[img_id] = []
            self.snr_log[img_id]  = []
            self.sf_bw[img_id]    = (sf, bw_hz)
        is_new = seq not in self.seen[img_id]
        self.seen[img_id].add(seq)
        self.buffers[img_id][seq] = payload
        self.t_last[img_id]       = time.time()
        self.last_rxpk[img_id]    = rxpk
        if rssi is not None: self.rssi_log[img_id].append(rssi)
        if snr  is not None: self.snr_log[img_id].append(snr)
        return is_new

    def is_complete(self, img_id: int) -> bool:
        return (img_id in self.buffers
                and len(self.buffers[img_id]) >= self.totals.get(img_id, -1))

    def unique_received(self, img_id: int) -> set:
        return set(self.buffers.get(img_id, {}).keys())

    def reassemble(self, img_id: int):
        """Retorna (img_bytes, latency_s, n_duplicados).
        Fragmentos faltantes se sustituyen por ceros para que la imagen
        parcial pueda abrirse (bloques negros en las zonas perdidas)."""
        buf       = self.buffers[img_id]
        total     = self.totals[img_id]
        full_size = max((len(v) for v in buf.values()), default=0)
        data      = b"".join(buf[i] if i in buf else bytes(full_size)
                             for i in range(total))
        latency   = self.t_last[img_id] - self.t_first[img_id]
        dups      = max(len(self.seen[img_id]) - total, 0)
        return data, latency, dups


# ── Finalización de imagen ────────────────────────────────────────────────────
def finalize_image(img_id: int, mode: str, reassembler: ImageReassembler,
                   completed: list, done_set: set,
                   sock: socket.socket, pull_addr, pull_token: bytes,
                   out_dir: str):
    """
    Reensambla, calcula métricas, guarda archivo, registra CSV y —si aplica—
    envía el downlink de retroalimentación (ACK para ARQ o BVACK para MPLR).
    Idempotente: si img_id ya está en done_set, retorna sin hacer nada.
    """
    if img_id in done_set:
        return
    done_set.add(img_id)

    img_bytes, latency, dups = reassembler.reassemble(img_id)
    n_total   = reassembler.totals[img_id]
    recv_seqs = reassembler.unique_received(img_id)
    n_recv    = len(recv_seqs)
    pdr       = n_recv / n_total * 100 if n_total > 0 else 0.0

    sf, bw_hz = reassembler.sf_bw.get(img_id, (0, 0))

    # Tamaño máximo de datos por fragmento (= MTU − HEADER_SIZE para frags completos)
    max_data  = max((len(reassembler.buffers[img_id].get(s, b''))
                     for s in recv_seqs), default=0)

    # Bytes de overhead real en el canal por fragmento:
    #   4B RadioHead (adafruit_rfm9x, no desactivable) + 5B header fragmentador
    RADIOHEAD_HDR = 4
    overhead_per_frag = RADIOHEAD_HDR + HEADER_SIZE   # 9 bytes

    # ToA en el aire: RadioHead(4) + frag_header(5) + datos = full frame
    toa_frag  = toa_seconds(overhead_per_frag + max_data, sf, bw_hz)

    # Overhead = todos los bytes de cabecera / bytes totales transmitidos en el canal
    overhead_b   = overhead_per_frag * n_total
    total_wire_b = len(img_bytes) + overhead_b
    overhead_pct = overhead_b / total_wire_b * 100 if total_wire_b > 0 else 0.0

    rssi_list = reassembler.rssi_log.get(img_id, [])
    snr_list  = reassembler.snr_log.get(img_id, [])
    rssi_avg  = sum(rssi_list) / len(rssi_list) if rssi_list else None
    snr_avg   = sum(snr_list)  / len(snr_list)  if snr_list  else None

    # Detectar formato del archivo por magic bytes
    if img_bytes[:4] == b'RIFF' and img_bytes[8:12] == b'WEBP':
        ext = ".webp"
    elif img_bytes[:2] == b'\xff\xd8':
        ext = ".jpg"
    else:
        ext = ".bin"
    suffix   = "" if n_recv == n_total else f"_PARCIAL_{n_recv}de{n_total}"
    out_path = os.path.join(out_dir, f"img_{img_id:03d}{suffix}{ext}")
    with open(out_path, "wb") as f:
        f.write(img_bytes)

    estado = "COMPLETA" if n_recv == n_total else f"PARCIAL({n_recv}/{n_total})"
    print(f"\n[{ts()}] Imagen {img_id:03d} {estado} → {out_path}")
    print(f"  PDR={pdr:.1f}%  latencia={latency:.3f}s"
          f"  overhead={overhead_pct:.2f}%  dups={dups}")
    if rssi_avg is not None:
        print(f"  RSSI_avg={rssi_avg:.1f} dBm  SNR_avg={snr_avg:.1f} dB")

    # ── Downlink de retroalimentación ─────────────────────────────────────────
    last_rxpk = reassembler.last_rxpk.get(img_id, {})

    if mode == "arq" and pull_addr:
        # ARQ: el ACK ya fue enviado fragmento a fragmento; aquí no hay acción extra.
        pass

    elif mode == "mplr" and pull_addr:
        # MPLR: enviar BVACK con el mapa completo de bits recibidos
        bvack_raw = RADIOHEAD_BCAST + build_bvack(img_id, recv_seqs, n_total)
        resp      = make_pull_resp(pull_token, bvack_raw, last_rxpk)
        sock.sendto(resp, pull_addr)
        missing = [i for i in range(n_total) if i not in recv_seqs]
        print(f"  → BVACK enviado: {n_recv}/{n_total} bits"
              f"  faltantes={missing[:10]}{'…' if len(missing) > 10 else ''}")

    completed.append({
        "Protocolo":           mode.upper(),
        "img_id":              img_id,
        "SF":                  sf,
        "BW_kHz":              bw_hz // 1000 if bw_hz else 0,
        "MTU_canal_B":         max_data + overhead_per_frag,  # datos + 5B frag_hdr + 4B RadioHead
        "Payload_Total_B":     len(img_bytes),
        "Fragmentos_Enviados": n_total,
        "Fragmentos_Recibidos": n_recv,
        "PDR_pct":             round(pdr, 2),
        "Retransmisiones_est": dups,
        "Latencia_Total_s":    round(latency, 4),
        "ToA_ms_frag":         round(toa_frag * 1000, 2),
        "Overhead_pct":        round(overhead_pct, 2),
        "RSSI_avg_dBm":        round(rssi_avg, 1) if rssi_avg is not None else "",
        "SNR_avg_dB":          round(snr_avg, 1)  if snr_avg  is not None else "",
    })
    print()


# ── Loop principal ────────────────────────────────────────────────────────────
def run(mode: str, port: int, out_dir: str, burst_timeout: float):
    os.makedirs(out_dir, exist_ok=True)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", port))
    sock.settimeout(0.5)   # poll frecuente para detectar fin de ráfaga por timeout

    reassembler = ImageReassembler()
    pull_addr   = None
    pull_token  = b'\x00\x00'
    done_set    = set()   # img_ids ya finalizados
    pkt_total   = 0
    completed   = []

    ts_tag   = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = os.path.join(out_dir, f"metricas_{mode}_{ts_tag}.csv")

    print(f"[{ts()}] Modo={mode.upper()}  UDP 0.0.0.0:{port}")
    print(f"[{ts()}] Salida={out_dir}  burst_timeout={burst_timeout:.1f}s")
    print("-" * 70)

    try:
        while True:
            # ── Detección de fin de ráfaga por timeout (todos los modos) ──────
            # burst_timeout CLI es el mínimo garantizado; para canales lentos
            # (SF≥10/BW125) se usa el guard interval real del transmisor + 2 s,
            # calculado a partir del SF/BW del primer fragmento recibido.
            for img_id, t_rx in list(reassembler.t_last.items()):
                if img_id in done_set:
                    continue
                sf_img, bw_img = reassembler.sf_bw.get(img_id, (0, 0))
                if sf_img > 0 and bw_img > 0:
                    toa_frag = toa_seconds(252, sf_img, bw_img)
                    if mode in ("mplr", "blind"):
                        # guard = ToA × 1.20 (transmisor) + 2 s margen de red
                        dyn_timeout = toa_frag * 1.20 + 2.0
                    else:  # arq
                        # peor caso: ToA_UL + ToA_ACK + proc_margin, × 2 (factor ARQ)
                        toa_ack = toa_seconds(10, sf_img, bw_img)
                        dyn_timeout = (toa_frag + toa_ack + 0.4) * 2 + 5.0
                else:
                    dyn_timeout = burst_timeout
                effective_timeout = max(dyn_timeout, burst_timeout)
                if reassembler.is_complete(img_id) or \
                        (time.time() - t_rx) > effective_timeout:
                    finalize_image(img_id, mode, reassembler, completed,
                                   done_set, sock, pull_addr, pull_token,
                                   out_dir)

            # ── Recepción UDP ─────────────────────────────────────────────────
            try:
                raw_udp, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue

            if len(raw_udp) < 4 or raw_udp[0] != PROTOCOL_VERSION:
                continue

            ptype = raw_udp[3]
            token = raw_udp[1:3]

            if ptype == PUSH_DATA:
                sock.sendto(make_proto_ack(token, PUSH_ACK), addr)
                if len(raw_udp) <= 12:
                    continue
                try:
                    js = json.loads(raw_udp[12:].decode("utf-8"))
                except Exception:
                    continue

                for rxpk in js.get("rxpk", []):
                    # Decodificar payload base64
                    raw_lora = b""
                    try:
                        raw_lora = base64.b64decode(rxpk.get("data", ""))
                    except Exception:
                        continue

                    # Quitar 4 bytes RadioHead prepend por adafruit_rfm9x
                    RADIOHEAD_HDR = 4
                    if len(raw_lora) < RADIOHEAD_HDR + HEADER_SIZE:
                        continue
                    raw_lora = raw_lora[RADIOHEAD_HDR:]

                    img_id, seq, total = parse_header(raw_lora)
                    frag_data = raw_lora[HEADER_SIZE:]

                    # Descartar silenciosamente paquetes con cabecera incoherente
                    # (interferentes de otros dispositivos LoRa en el mismo canal).
                    # Un fragmento válido tiene seq < total, total > 0, al menos
                    # 1 byte de payload real, y total ≤ 500 (nuestras imágenes
                    # de ~3 KB a MTU=248 generan ≤ 12 fragmentos; cualquier
                    # total mayor es tráfico ajeno — Chen et al. 2019).
                    if total == 0 or seq >= total or len(frag_data) == 0 or total > 500:
                        continue

                    rssi  = rxpk.get("rssi")
                    snr   = rxpk.get("lsnr")
                    datr  = rxpk.get("datr", "")
                    sf, bw_hz = parse_datr(datr)

                    pkt_total += 1
                    is_new = reassembler.add(
                        img_id, seq, total, frag_data,
                        rssi, snr, sf or 0, bw_hz or 0, rxpk)

                    tag = "RX " if is_new else "DUP"
                    print(f"[{ts()}] {tag} img={img_id}"
                          f"  frag={seq+1:03d}/{total}"
                          f"  {len(raw_lora) + RADIOHEAD_HDR}B"
                          f"  {datr}"
                          f"  RSSI={rssi} dBm  SNR={snr} dB")

                    # ── ARQ: ACK por cada fragmento recibido (nuevos Y duplicados) ─
                    # Si el Pi no recibió el ACK, retransmite el mismo fragmento;
                    # el receptor debe ACKear ese intento también (no solo el primero).
                    if mode == "arq" and pull_addr:
                        ack_dl = (RADIOHEAD_BCAST
                                  + ACK_PREFIX
                                  + struct.pack(">BH", img_id & 0xFF, seq))
                        resp = make_pull_resp(pull_token, ack_dl, rxpk)
                        sock.sendto(resp, pull_addr)
                        tag_ack = "ACK" if is_new else "ACK(dup)"
                        print(f"         → {tag_ack}(frag={seq}) enviado")

                    # ── ARQ: finalizar cuando imagen completa ──────────────────
                    if mode == "arq" and reassembler.is_complete(img_id):
                        finalize_image(img_id, mode, reassembler, completed,
                                       done_set, sock, pull_addr, pull_token,
                                       out_dir)

            elif ptype == PULL_DATA:
                pull_addr  = addr
                pull_token = token
                sock.sendto(make_proto_ack(token, PULL_ACK), addr)

            elif ptype == TX_ACK:
                try:
                    tx_js = json.loads(raw_udp[4:].decode("utf-8")) if len(raw_udp) > 4 else {}
                    err   = tx_js.get("txpk_ack", {}).get("error", "NONE")
                    if err in ("NONE", "", "OK"):
                        print(f"[{ts()}] TX_ACK OK")
                    else:
                        # COLLISION/TOO_LATE/TX_FREQ → el gateway no transmitió el downlink.
                        # En modo ARQ esto implica que el Pi no recibirá el ACK y retransmitirá.
                        print(f"[{ts()}] TX_ACK ERROR [{err}] — downlink NO transmitido por gateway")
                except Exception:
                    print(f"[{ts()}] TX_ACK recibido (sin JSON)")

    except KeyboardInterrupt:
        print(f"\n[{ts()}] Detenido por el usuario.")
        print(f"  Fragmentos LoRa procesados : {pkt_total}")
        print(f"  Imágenes finalizadas       : {len(completed)}")
    finally:
        sock.close()
        if completed:
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=completed[0].keys())
                writer.writeheader()
                writer.writerows(completed)
            print(f"  Métricas CSV               : {csv_path}")


# ── Entrada principal ─────────────────────────────────────────────────────────
if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description="Receptor PC — Fase 2 Capa Transporte (MPLR / ARQ / Blind)")
    p.add_argument("--mode",          choices=["mplr", "arq", "blind"],
                   default="mplr",
                   help="Protocolo: mplr=ráfaga+BVACK, arq=Stop-and-Wait+ACK,"
                        " blind=ráfaga sin feedback (default: %(default)s)")
    p.add_argument("--port",          type=int,   default=1700,
                   help="Puerto UDP Semtech PF (default: %(default)s)")
    p.add_argument("--out-dir",       default="resultados_fase2",
                   help="Directorio de salida para imágenes y CSV")
    p.add_argument("--burst-timeout", type=float, default=3.0,
                   help="Segundos sin nuevos fragmentos para declarar fin de ráfaga"
                        " (aplica a mplr y blind, default: %(default)s s)")
    args = p.parse_args()
    run(args.mode, args.port, args.out_dir, args.burst_timeout)
