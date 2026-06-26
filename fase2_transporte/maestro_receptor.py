"""
maestro_receptor.py   (corre en la PC)
══════════════════════════════════════════════════════════════════════════════
Receptor único para la campaña intercalada MPLR/ARQ de la Fase 2.

Escucha el UDP del Semtech Packet Forwarder (Heltec HT-M7603) y atiende cada
ráfaga según su protocolo. Como ambos protocolos comparten el MISMO canal
(misma SF/BW/freq dentro de un modo de distancia), el protocolo NO se puede
inferir del canal: se recupera del BIT ALTO del img_id que el transmisor
codifica en el header de fragmentación:

    img_id & 0x80 == 0  →  MPLR   (al final de la ráfaga responde un BVACK)
    img_id & 0x80 == 1  →  ARQ    (responde un ACK por cada fragmento recibido)
    iteración          =  img_id & 0x7F

Una sola ejecución cubre las 60 ráfagas (corre hasta Ctrl-C). El CSV se escribe
fila por fila (flush inmediato) para que nunca se pierdan datos aunque se
interrumpa a mitad.

────────────────────────────────────────────────────────────────────────────────
MÉTRICAS — CSV DEL RECEPTOR (este script)
────────────────────────────────────────────────────────────────────────────────
Una fila por imagen finalizada (capturadas en el lado del enlace):

  Timestamp, Modo_Distancia, Protocolo, Iteracion, img_id,
  SF, BW_kHz, Freq_MHz, MTU_canal_B, Payload_Total_B,
  Fragmentos_Esperados, Fragmentos_Recibidos, Fragmentos_RX_Total, Duplicados,
  PDR_pct, Latencia_Total_s, ToA_ms_frag, Overhead_pct,
  RSSI_avg_dBm, RSSI_min_dBm, RSSI_max_dBm, RSSI_std_dB,
  SNR_avg_dB,  SNR_min_dB,  SNR_max_dB,  SNR_std_dB

  Modo_Distancia : 'corta' si BW≥250kHz, 'media' en caso contrario.
  MTU_canal_B    = datos_frag + 5B (header fragmentador) + 4B (RadioHead).
  Overhead_pct   = (9B × N_frags) / bytes_totales_canal × 100.
  *_std          : desviación estándar poblacional (métrica de estabilidad, Fase 3).

Uso:
    python maestro_receptor.py [--port 1700] [--out-dir resultados_fase2]
        [--burst-timeout 3.0] [--csv ruta.csv]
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
import statistics

from fragmentador import parse_header, HEADER_SIZE

# ── Constantes Semtech UDP PF ─────────────────────────────────────────────────
PROTOCOL_VERSION = 0x02
PUSH_DATA = 0x00; PUSH_ACK = 0x01; PULL_DATA = 0x02
PULL_ACK  = 0x04; PULL_RESP = 0x03; TX_ACK   = 0x05

RADIOHEAD_BCAST = bytes([0xFF, 0xFF, 0x00, 0x00])
RADIOHEAD_HDR   = 4

BVACK_PREFIX = b'BVACK'
ACK_PREFIX   = b'ACK'
PROTO_BIT    = 0x80   # bit alto del img_id: 0=MPLR, 1=ARQ


def proto_of(img_id: int) -> str:
    return "ARQ" if (img_id & PROTO_BIT) else "MPLR"


def iter_of(img_id: int) -> int:
    return img_id & 0x7F


# ── Utilidades ────────────────────────────────────────────────────────────────
def ts() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]


def toa_seconds(payload_bytes: int, sf: int, bw_hz: int,
                cr: int = 1, preamble: int = 8, crc: bool = True) -> float:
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
    """'SF8BW500' → (8, 500_000)."""
    m = re.match(r'SF(\d+)BW(\d+)', datr or "")
    if m:
        return int(m.group(1)), int(m.group(2)) * 1000
    return None, None


def make_proto_ack(token: bytes, ack_type: int) -> bytes:
    return bytes([PROTOCOL_VERSION]) + token + bytes([ack_type])


def make_pull_resp(token: bytes, dl_payload: bytes, rxpk: dict) -> bytes:
    """PULL_RESP con downlink inmediato. dl_payload incluye el RadioHead.
    freq/datr copiados del rxpk para responder por el mismo canal."""
    txpk = {
        "imme": True,
        "freq": rxpk.get("freq", 904.6),
        "rfch": 0,
        "powe": 20,
        "modu": "LORA",
        "datr": rxpk.get("datr", "SF8BW500"),
        "codr": "4/5",
        "ipol": False,
        "size": len(dl_payload),
        "data": base64.b64encode(dl_payload).decode(),
    }
    body = json.dumps({"txpk": txpk}).encode()
    return bytes([PROTOCOL_VERSION]) + token + bytes([PULL_RESP]) + body


def build_bvack(img_id: int, received_seqs: set, total_frags: int) -> bytes:
    bvec_len = math.ceil(total_frags / 8)
    bitvec   = bytearray(bvec_len)
    for seq in received_seqs:
        if 0 <= seq < total_frags:
            bitvec[seq // 8] |= (1 << (seq % 8))
    return (BVACK_PREFIX
            + struct.pack(">BHH", img_id & 0xFF, len(received_seqs), total_frags)
            + bytes(bitvec))


def send_bvack(img_id, reassembler, sock, pull_addr, pull_token):
    """Envía un BVACK con el mapa de bits actual (qué fragmentos se recibieron).
    Usado tanto para pedir retransmisión (ronda intermedia) como para confirmar
    la imagen completa (ronda final). Retorna la lista de faltantes."""
    n_total   = reassembler.totals[img_id]
    recv_seqs = reassembler.unique_received(img_id)
    last_rxpk = reassembler.last_rxpk.get(img_id, {})
    if pull_addr:
        bvack_raw = RADIOHEAD_BCAST + build_bvack(img_id, recv_seqs, n_total)
        sock.sendto(make_pull_resp(pull_token, bvack_raw, last_rxpk), pull_addr)
    return [i for i in range(n_total) if i not in recv_seqs]


# ── Reensamblador ─────────────────────────────────────────────────────────────
class ImageReassembler:
    def __init__(self):
        self.buffers   = {}
        self.totals    = {}
        self.t_first   = {}
        self.t_last    = {}
        self.seen      = {}     # set de seq vistos (cuenta dups vía contador aparte)
        self.n_rx      = {}     # nº TOTAL de fragmentos recibidos (incl. dups)
        self.rssi_log  = {}
        self.snr_log   = {}
        self.sf_bw     = {}
        self.freq      = {}
        self.last_rxpk = {}

    def add(self, img_id, seq, total, payload, rssi, snr, sf, bw_hz, freq, rxpk):
        if img_id not in self.buffers:
            self.buffers[img_id]  = {}
            self.totals[img_id]   = total
            self.t_first[img_id]  = time.time()
            self.seen[img_id]     = set()
            self.n_rx[img_id]     = 0
            self.rssi_log[img_id] = []
            self.snr_log[img_id]  = []
            self.sf_bw[img_id]    = (sf, bw_hz)
            self.freq[img_id]     = freq
        is_new = seq not in self.seen[img_id]
        self.seen[img_id].add(seq)
        self.buffers[img_id][seq] = payload
        self.t_last[img_id]       = time.time()
        self.last_rxpk[img_id]    = rxpk
        self.n_rx[img_id]        += 1
        if rssi is not None: self.rssi_log[img_id].append(rssi)
        if snr  is not None: self.snr_log[img_id].append(snr)
        return is_new

    def is_complete(self, img_id):
        return (img_id in self.buffers
                and len(self.buffers[img_id]) >= self.totals.get(img_id, -1))

    def unique_received(self, img_id):
        return set(self.buffers.get(img_id, {}).keys())

    def reassemble(self, img_id):
        buf       = self.buffers[img_id]
        total     = self.totals[img_id]
        full_size = max((len(v) for v in buf.values()), default=0)
        data      = b"".join(buf[i] if i in buf else bytes(full_size)
                             for i in range(total))
        latency   = self.t_last[img_id] - self.t_first[img_id]
        return data, latency


# ── Estadísticos de RSSI/SNR ──────────────────────────────────────────────────
def stats4(values):
    """Retorna (avg, mn, mx, std) o ('','','','') si no hay datos."""
    if not values:
        return "", "", "", ""
    avg = sum(values) / len(values)
    mn  = min(values)
    mx  = max(values)
    std = statistics.pstdev(values) if len(values) > 1 else 0.0
    return round(avg, 1), round(mn, 1), round(mx, 1), round(std, 2)


CSV_FIELDS = [
    "Timestamp", "Modo_Distancia", "Protocolo", "Iteracion", "img_id",
    "SF", "BW_kHz", "Freq_MHz", "MTU_canal_B", "Payload_Total_B",
    "Fragmentos_Esperados", "Fragmentos_Recibidos", "Fragmentos_RX_Total",
    "Duplicados", "PDR_pct", "Latencia_Total_s", "ToA_ms_frag", "Overhead_pct",
    "RSSI_avg_dBm", "RSSI_min_dBm", "RSSI_max_dBm", "RSSI_std_dB",
    "SNR_avg_dB", "SNR_min_dB", "SNR_max_dB", "SNR_std_dB",
]


# ── Finalización de imagen ────────────────────────────────────────────────────
def finalize_image(img_id, reassembler, done_set, sock, pull_addr,
                   pull_token, out_dir, writer, fcsv, send_feedback=True):
    """send_feedback=False cuando se abandona la imagen porque el TX ya avanzó a
    la siguiente ráfaga (barrera secuencial): mandar un BVACK tardío sería inútil
    y solo interferiría —half-duplex— con la ráfaga nueva en curso."""
    if img_id in done_set:
        return
    done_set.add(img_id)

    mode      = proto_of(img_id)
    img_bytes, latency = reassembler.reassemble(img_id)
    n_total   = reassembler.totals[img_id]
    recv_seqs = reassembler.unique_received(img_id)
    n_recv    = len(recv_seqs)
    n_rx_tot  = reassembler.n_rx.get(img_id, n_recv)
    dups      = max(n_rx_tot - n_recv, 0)
    pdr       = n_recv / n_total * 100 if n_total > 0 else 0.0

    sf, bw_hz = reassembler.sf_bw.get(img_id, (0, 0))
    freq      = reassembler.freq.get(img_id, "")
    modo_dist = "corta" if bw_hz >= 250_000 else "media"

    max_data  = max((len(reassembler.buffers[img_id].get(s, b''))
                     for s in recv_seqs), default=0)

    overhead_per_frag = RADIOHEAD_HDR + HEADER_SIZE   # 9 B
    toa_frag  = toa_seconds(overhead_per_frag + max_data, sf, bw_hz)

    overhead_b   = overhead_per_frag * n_total
    total_wire_b = len(img_bytes) + overhead_b
    overhead_pct = overhead_b / total_wire_b * 100 if total_wire_b > 0 else 0.0

    rssi_avg, rssi_min, rssi_max, rssi_std = stats4(reassembler.rssi_log.get(img_id, []))
    snr_avg,  snr_min,  snr_max,  snr_std  = stats4(reassembler.snr_log.get(img_id, []))

    # Guardar imagen reensamblada (formato detectado por magic bytes)
    if img_bytes[:4] == b'RIFF' and img_bytes[8:12] == b'WEBP':
        ext = ".webp"
    elif img_bytes[:2] == b'\xff\xd8':
        ext = ".jpg"
    else:
        ext = ".bin"
    suffix   = "" if n_recv == n_total else f"_PARCIAL_{n_recv}de{n_total}"
    out_path = os.path.join(
        out_dir, f"img_{mode}_it{iter_of(img_id):02d}_id{img_id:03d}{suffix}{ext}")
    with open(out_path, "wb") as f:
        f.write(img_bytes)

    estado = "COMPLETA" if n_recv == n_total else f"PARCIAL({n_recv}/{n_total})"
    print(f"\n[{ts()}] {mode} it{iter_of(img_id):02d} (img_id={img_id}) "
          f"{estado} → {os.path.basename(out_path)}")
    print(f"  PDR={pdr:.1f}%  latencia={latency:.3f}s  overhead={overhead_pct:.2f}%"
          f"  dups={dups}")
    if rssi_avg != "":
        print(f"  RSSI={rssi_avg} dBm (σ={rssi_std})  SNR={snr_avg} dB (σ={snr_std})")

    # ── Downlink de retroalimentación (BVACK final para MPLR) ─────────────────
    if mode == "MPLR" and send_feedback:
        missing = send_bvack(img_id, reassembler, sock, pull_addr, pull_token)
        print(f"  → BVACK final: {n_recv}/{n_total}"
              f"  faltantes={missing[:10]}{'…' if len(missing) > 10 else ''}")
    # ARQ: los ACK ya se enviaron fragmento a fragmento; aquí no hay acción extra.

    row = {
        "Timestamp":            datetime.datetime.now().isoformat(timespec="seconds"),
        "Modo_Distancia":       modo_dist,
        "Protocolo":            mode,
        "Iteracion":            iter_of(img_id) + 1,
        "img_id":               img_id,
        "SF":                   sf,
        "BW_kHz":               bw_hz // 1000 if bw_hz else 0,
        "Freq_MHz":             freq,
        "MTU_canal_B":          max_data + overhead_per_frag,
        "Payload_Total_B":      len(img_bytes),
        "Fragmentos_Esperados": n_total,
        "Fragmentos_Recibidos": n_recv,
        "Fragmentos_RX_Total":  n_rx_tot,
        "Duplicados":           dups,
        "PDR_pct":              round(pdr, 2),
        "Latencia_Total_s":     round(latency, 4),
        "ToA_ms_frag":          round(toa_frag * 1000, 2),
        "Overhead_pct":         round(overhead_pct, 2),
        "RSSI_avg_dBm":         rssi_avg,
        "RSSI_min_dBm":         rssi_min,
        "RSSI_max_dBm":         rssi_max,
        "RSSI_std_dB":          rssi_std,
        "SNR_avg_dB":           snr_avg,
        "SNR_min_dB":           snr_min,
        "SNR_max_dB":           snr_max,
        "SNR_std_dB":           snr_std,
    }
    writer.writerow(row)
    fcsv.flush()


# ── Loop principal ────────────────────────────────────────────────────────────
def run(port, out_dir, burst_timeout, csv_path, max_rondas):
    os.makedirs(out_dir, exist_ok=True)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", port))
    sock.settimeout(0.5)

    reassembler  = ImageReassembler()
    pull_addr    = None
    pull_token   = b'\x00\x00'
    done_set     = set()
    bvacks_sent  = {}   # img_id (MPLR) → nº de BVACK de retransmisión ya enviados
    recv_last_bv = {}   # img_id (MPLR) → nº de frags únicos al enviar el último BVACK
    no_prog      = {}   # img_id (MPLR) → BVACKs consecutivos sin progreso
    pkt_total    = 0
    NO_PROG_MAX  = 2    # tras 2 BVACK sin ningún frag nuevo → bajada muerta, cerrar

    ts_tag   = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = csv_path or os.path.join(out_dir, f"rx_campania_{ts_tag}.csv")
    fcsv     = open(csv_path, "w", newline="", encoding="utf-8")
    writer   = csv.DictWriter(fcsv, fieldnames=CSV_FIELDS)
    writer.writeheader()
    fcsv.flush()

    print(f"[{ts()}] Receptor de campaña  UDP 0.0.0.0:{port}")
    print(f"[{ts()}] Protocolo auto-detectado por img_id&0x80 (MPLR/ARQ)")
    print(f"[{ts()}] Salida={out_dir}   CSV={csv_path}   burst_timeout={burst_timeout:.1f}s")
    print(f"[{ts()}] MPLR retransmisión: hasta {max_rondas} rondas vía BVACK"
          f"  (corte por sin-progreso tras {NO_PROG_MAX})")
    print(f"[{ts()}] Barrera secuencial: ráfaga nueva cierra la previa pendiente")
    print(f"[{ts()}] Corriendo hasta Ctrl-C…")
    print("-" * 78)

    try:
        while True:
            # ── Detección de fin de ráfaga ────────────────────────────────────
            for img_id, t_rx in list(reassembler.t_last.items()):
                if img_id in done_set:
                    continue
                mode = proto_of(img_id)
                sf_img, bw_img = reassembler.sf_bw.get(img_id, (0, 0))

                # Imagen completa → finalizar de inmediato (cualquier modo)
                if reassembler.is_complete(img_id):
                    finalize_image(img_id, reassembler, done_set, sock,
                                   pull_addr, pull_token, out_dir, writer, fcsv)
                    continue

                silent = time.time() - t_rx

                if mode == "MPLR":
                    # ── Clave: NO pedir retransmisión mientras la ráfaga inicial
                    # pueda seguir en curso. Las secuencias por ENCIMA del máximo
                    # recibido aún no fueron enviadas por el TX (no es que se hayan
                    # perdido: aún no era su turno). Solo se consideran perdidas las
                    # secuencias que ya "pasaron" (huecos por debajo del high-water)
                    # o la cola, tras esperar lo que tardaría en llegar el resto del
                    # burst. Esto evita BVACK prematuros que, vía downlink half-dúplex
                    # del gateway, bloquean el propio uplink en curso.
                    n_total = reassembler.totals[img_id]
                    recv    = reassembler.unique_received(img_id)
                    highest = max(recv) if recv else -1
                    frames_pending = n_total - 1 - highest   # seqs aún NO enviadas

                    # Airtime+guard por fragmento que aplica el TX (≈ ToA×1.2),
                    # estimado del tamaño real del fragmento (mtu+4 en el aire).
                    frame_b = (max((len(reassembler.buffers[img_id][s]) for s in recv),
                                   default=0) + RADIOHEAD_HDR + HEADER_SIZE)
                    if sf_img > 0 and bw_img > 0:
                        inter_frag = toa_seconds(frame_b, sf_img, bw_img) * 1.20
                    else:
                        inter_frag = 1.5

                    if frames_pending <= 0:
                        # Ya llegó el último fragmento → ráfaga terminada con huecos
                        # internos; el TX ya está escuchando → BVACK rápido.
                        burst_over_wait = max(inter_frag * 1.5, 1.5)
                    else:
                        # Falta ver la cola: esperar a que el resto del burst llegue
                        # antes de concluir pérdida (no pedir lo que aún no era su turno).
                        burst_over_wait = frames_pending * inter_frag + max(2 * inter_frag, 3.0)

                    if silent <= max(burst_over_wait, burst_timeout):
                        continue   # ráfaga aún en curso → NO pedir retransmisión

                    # Ráfaga terminada con faltantes → solicitar retransmisión.
                    # Dos frenos para no "spamear" BVACKs cuando el enlace de
                    # bajada está muerto (típico a larga distancia):
                    #   (a) sin-progreso: si los últimos NO_PROG_MAX BVACK no
                    #       trajeron ningún fragmento nuevo, el TX no responde.
                    #   (b) tope duro de max_rondas+1 BVACKs.
                    rounds_sent = bvacks_sent.get(img_id, 0)
                    n_recv_now  = len(reassembler.unique_received(img_id))
                    if rounds_sent > 0:
                        if n_recv_now > recv_last_bv.get(img_id, 0):
                            no_prog[img_id] = 0          # llegaron frags → seguir
                        else:
                            no_prog[img_id] = no_prog.get(img_id, 0) + 1

                    if no_prog.get(img_id, 0) >= NO_PROG_MAX or \
                            rounds_sent >= max_rondas + 1:
                        # Bajada muerta o rondas agotadas → cerrar parcial
                        finalize_image(img_id, reassembler, done_set, sock,
                                       pull_addr, pull_token, out_dir, writer, fcsv)
                    else:
                        missing = send_bvack(img_id, reassembler, sock,
                                             pull_addr, pull_token)
                        bvacks_sent[img_id]  = rounds_sent + 1
                        recv_last_bv[img_id] = n_recv_now
                        reassembler.t_last[img_id] = time.time()  # reabrir ventana
                        print(f"[{ts()}] {mode} it{iter_of(img_id):02d} "
                              f"BVACK#{rounds_sent+1} → pide retransmisión: "
                              f"faltan {len(missing)} {missing[:10]}"
                              f"{'…' if len(missing) > 10 else ''}")

                else:  # ARQ: stop-and-wait; el silencio largo = TX agotó reintentos
                    if sf_img > 0 and bw_img > 0:
                        toa_frag = toa_seconds(252, sf_img, bw_img)
                        toa_ack  = toa_seconds(10, sf_img, bw_img)
                        dyn_timeout = (toa_frag + toa_ack + 0.4) * 2 + 5.0
                    else:
                        dyn_timeout = burst_timeout
                    if silent > max(dyn_timeout, burst_timeout):
                        finalize_image(img_id, reassembler, done_set, sock,
                                       pull_addr, pull_token, out_dir, writer, fcsv)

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
                    try:
                        raw_lora = base64.b64decode(rxpk.get("data", ""))
                    except Exception:
                        continue

                    if len(raw_lora) < RADIOHEAD_HDR + HEADER_SIZE:
                        continue
                    raw_lora = raw_lora[RADIOHEAD_HDR:]

                    img_id, seq, total = parse_header(raw_lora)
                    frag_data = raw_lora[HEADER_SIZE:]

                    # Descartar paquetes con cabecera incoherente (tráfico ajeno)
                    if total == 0 or seq >= total or len(frag_data) == 0 or total > 500:
                        continue
                    if img_id in done_set:
                        # Ráfaga ya finalizada. En ARQ re-ACKear (por si se perdió
                        # el ACK del último fragmento y el TX lo retransmite), sin
                        # re-procesar ni duplicar filas. En MPLR NO re-mandar BVACK:
                        # prolongaría una imagen ya cerrada e interferiría con la
                        # ráfaga en curso; dejamos que el TX agote su timeout.
                        if pull_addr and proto_of(img_id) == "ARQ":
                            ack_dl = (RADIOHEAD_BCAST + ACK_PREFIX
                                      + struct.pack(">BH", img_id & 0xFF, seq))
                            sock.sendto(make_pull_resp(pull_token, ack_dl, rxpk), pull_addr)
                        continue

                    # ── Barrera de ráfaga secuencial ──────────────────────────
                    # El TX es estrictamente secuencial: recibir un fragmento de
                    # OTRO img_id implica que el TX ya abandonó cualquier ráfaga
                    # previa pendiente. La cerramos YA y SIN feedback (el TX ya no
                    # escucha; un BVACK tardío solo interferiría —half-duplex— con
                    # esta ráfaga nueva). Elimina los "saltos" y BVACK rezagados.
                    for other in list(reassembler.t_last.keys()):
                        if other != img_id and other not in done_set:
                            print(f"[{ts()}] {proto_of(other)} it{iter_of(other):02d}"
                                  f" abandonado — entró ráfaga nueva "
                                  f"{proto_of(img_id)} it{iter_of(img_id):02d}")
                            finalize_image(other, reassembler, done_set, sock,
                                           pull_addr, pull_token, out_dir,
                                           writer, fcsv, send_feedback=False)

                    rssi  = rxpk.get("rssi")
                    snr   = rxpk.get("lsnr")
                    datr  = rxpk.get("datr", "")
                    freq  = rxpk.get("freq", "")
                    sf, bw_hz = parse_datr(datr)
                    mode  = proto_of(img_id)

                    pkt_total += 1
                    is_new = reassembler.add(
                        img_id, seq, total, frag_data,
                        rssi, snr, sf or 0, bw_hz or 0, freq, rxpk)

                    tag = "RX " if is_new else "DUP"
                    print(f"[{ts()}] {tag} {mode} it{iter_of(img_id):02d}"
                          f"  frag={seq+1:03d}/{total}  {datr}"
                          f"  RSSI={rssi} SNR={snr}")

                    # ── ARQ: ACK por cada fragmento (nuevos Y duplicados) ──────
                    if mode == "ARQ" and pull_addr:
                        ack_dl = (RADIOHEAD_BCAST + ACK_PREFIX
                                  + struct.pack(">BH", img_id & 0xFF, seq))
                        sock.sendto(make_pull_resp(pull_token, ack_dl, rxpk), pull_addr)

                    # ── Finalizar al completar la imagen (ARQ y MPLR) ──────────
                    # MPLR: al recibirse el último faltante (sea en la ráfaga
                    # inicial o en una retransmisión) se confirma con el BVACK
                    # final dentro de finalize_image, sin esperar el timeout.
                    if reassembler.is_complete(img_id):
                        finalize_image(img_id, reassembler, done_set, sock,
                                       pull_addr, pull_token, out_dir, writer, fcsv)

            elif ptype == PULL_DATA:
                pull_addr  = addr
                pull_token = token
                sock.sendto(make_proto_ack(token, PULL_ACK), addr)

            elif ptype == TX_ACK:
                try:
                    tx_js = json.loads(raw_udp[4:].decode("utf-8")) if len(raw_udp) > 4 else {}
                    err   = tx_js.get("txpk_ack", {}).get("error", "NONE")
                    if err not in ("NONE", "", "OK"):
                        print(f"[{ts()}] TX_ACK ERROR [{err}] — downlink NO transmitido")
                except Exception:
                    pass

    except KeyboardInterrupt:
        print(f"\n[{ts()}] Detenido por el usuario.")
        print(f"  Fragmentos LoRa procesados : {pkt_total}")
        print(f"  Imágenes finalizadas       : {len(done_set)}")
    finally:
        sock.close()
        fcsv.close()
        print(f"  Métricas CSV               : {csv_path}")


# ── Entrada principal ─────────────────────────────────────────────────────────
if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description="Maestro Receptor — campaña intercalada MPLR/ARQ (Fase 2)")
    p.add_argument("--port", type=int, default=1700,
                   help="Puerto UDP Semtech PF (default: %(default)s)")
    p.add_argument("--out-dir", default="resultados_fase2",
                   help="Directorio de salida para imágenes y CSV")
    p.add_argument("--burst-timeout", type=float, default=3.0,
                   help="Segundos mínimos sin nuevos fragmentos para cerrar ráfaga"
                        " (default: %(default)s)")
    p.add_argument("--max-rondas", type=int, default=3,
                   help="Máx rondas de retransmisión MPLR a solicitar vía BVACK;"
                        " debe coincidir con --max-rondas del transmisor"
                        " (default: %(default)s)")
    p.add_argument("--csv", default=None, help="Ruta explícita del CSV (opcional)")
    args = p.parse_args()
    run(args.port, args.out_dir, args.burst_timeout, args.csv, args.max_rondas)
