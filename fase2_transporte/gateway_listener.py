"""
gateway_listener.py
====================
Listener UDP para el Semtech UDP Packet Forwarder del Heltec HT-M7603.

Protocolo Semtech UDP PF (versión 2):
  Byte 0    : versión del protocolo (0x02)
  Bytes 1-2 : token aleatorio
  Byte 3    : tipo de paquete
               0x00 PUSH_DATA  (gateway → servidor, con rxpk JSON)
               0x02 PULL_DATA  (gateway → servidor, keepalive)
               0x05 TX_ACK     (gateway → servidor, confirma downlink)
  Bytes 4-11: EUI del gateway (solo en PUSH_DATA y PULL_DATA)
  Bytes 12+ : payload JSON     (solo en PUSH_DATA)

Uso:
    python gateway_listener.py [--port 1700] [--verbose]

Ejemplo de salida:
    [14:32:05] PUSH_DATA  gw=AA555A0000000000  freq=916.8 MHz  SF7BW500  RSSI=-45 SNR=10.2  size=12B
               payload hex: 01 00 05 00 00 00 68 65 6c 6c 6f 0a
               payload txt: .....hello.
"""

import socket
import struct
import json
import base64
import argparse
import datetime


PROTOCOL_VERSION = 0x02

# Tipos de paquete
PUSH_DATA = 0x00
PUSH_ACK  = 0x01
PULL_DATA = 0x02
PULL_RESP = 0x03
PULL_ACK  = 0x04
TX_ACK    = 0x05

TYPE_NAMES = {
    PUSH_DATA: "PUSH_DATA",
    PULL_DATA: "PULL_DATA",
    TX_ACK:    "TX_ACK",
}


def ts():
    return datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]


def parse_rxpk(rxpk: dict) -> str:
    freq  = rxpk.get("freq", "?")
    datr  = rxpk.get("datr", "?")
    rssi  = rxpk.get("rssi", "?")
    lsnr  = rxpk.get("lsnr", "?")
    size  = rxpk.get("size", "?")
    data_b64 = rxpk.get("data", "")

    raw = b""
    if data_b64:
        try:
            raw = base64.b64decode(data_b64)
        except Exception:
            raw = b""

    hex_str = " ".join(f"{b:02x}" for b in raw)
    try:
        txt = raw.decode("ascii", errors="replace")
    except Exception:
        txt = ""

    lines = [
        f"  freq={freq} MHz  {datr}  RSSI={rssi} dBm  SNR={lsnr} dB  size={size}B",
        f"  payload hex: {hex_str}",
        f"  payload txt: {txt}",
    ]
    return "\n".join(lines)


def make_ack(token: bytes, ack_type: int) -> bytes:
    return bytes([PROTOCOL_VERSION]) + token + bytes([ack_type])


def run(port: int, verbose: bool):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", port))
    sock.settimeout(1.0)

    print(f"[{ts()}] Escuchando en UDP 0.0.0.0:{port}  (Ctrl+C para salir)")
    print(f"[{ts()}] Asegúrate de que el gateway apunta a 192.168.18.35 puerto {port}")
    print("-" * 70)

    push_count = 0
    pull_count = 0
    packet_count = 0

    try:
        while True:
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue

            if len(data) < 4:
                continue

            version = data[0]
            token   = data[1:3]
            ptype   = data[3]

            if version != PROTOCOL_VERSION:
                if verbose:
                    print(f"[{ts()}] Paquete con versión inesperada {version:#x} desde {addr}")
                continue

            name = TYPE_NAMES.get(ptype, f"UNKNOWN({ptype:#x})")

            if ptype == PUSH_DATA:
                push_count += 1
                gw_eui = data[4:12].hex().upper() if len(data) >= 12 else "?"
                ack = make_ack(token, PUSH_ACK)
                sock.sendto(ack, addr)

                json_bytes = data[12:] if len(data) > 12 else b"{}"
                try:
                    payload = json.loads(json_bytes.decode("utf-8"))
                except Exception:
                    payload = {}

                rxpk_list = payload.get("rxpk", [])
                if rxpk_list:
                    for rxpk in rxpk_list:
                        packet_count += 1
                        print(f"[{ts()}] {name:<10} gw={gw_eui}  paquete #{packet_count}")
                        print(parse_rxpk(rxpk))
                        print(f"  raw rxpk: {json.dumps(rxpk)}")
                        print()
                else:
                    if verbose:
                        stat = payload.get("stat")
                        if stat:
                            print(f"[{ts()}] {name:<10} gw={gw_eui}  STAT: rxnb={stat.get('rxnb',0)} rxok={stat.get('rxok',0)}")
                        else:
                            print(f"[{ts()}] {name:<10} gw={gw_eui}  (sin rxpk)")

            elif ptype == PULL_DATA:
                pull_count += 1
                ack = make_ack(token, PULL_ACK)
                sock.sendto(ack, addr)
                if verbose:
                    gw_eui = data[4:12].hex().upper() if len(data) >= 12 else "?"
                    print(f"[{ts()}] {name:<10} gw={gw_eui}  (keepalive, respondido con PULL_ACK)")

            elif ptype == TX_ACK:
                if verbose:
                    print(f"[{ts()}] {name:<10} desde {addr}")

            else:
                if verbose:
                    print(f"[{ts()}] {name:<10} desde {addr}  len={len(data)}")

    except KeyboardInterrupt:
        print(f"\n[{ts()}] Detenido.")
        print(f"  PUSH_DATA recibidos : {push_count}")
        print(f"  PULL_DATA recibidos : {pull_count}")
        print(f"  Paquetes LoRa rx    : {packet_count}")
    finally:
        sock.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Listener UDP Semtech Packet Forwarder")
    parser.add_argument("--port",    type=int,  default=1700,  help="Puerto UDP (default: 1700)")
    parser.add_argument("--verbose", action="store_true",      help="Muestra keepalives y stat")
    args = parser.parse_args()
    run(args.port, args.verbose)
