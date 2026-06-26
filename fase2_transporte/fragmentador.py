"""
fragmentador.py
Compresión ROI-HSV y fragmentación de imagen para envío por LoRa.

Header de 5 bytes por fragmento:
  img_id   [1B] : identificador de imagen (0-255, wrap)
  seq_num  [2B] : índice de fragmento (0-based), big-endian
  total    [2B] : total de fragmentos, big-endian
"""

import struct
import math

HEADER_SIZE = 5


def compress_roi_hsv(image_path: str, quality: int = 30) -> bytes:
    """Lee los bytes crudos de una imagen ya comprimida por Fase 1 (WebP/JPEG).
    El parámetro quality se ignora aquí — la compresión se hizo en Fase 1."""
    with open(image_path, "rb") as f:
        return f.read()


def fragment(data: bytes, mtu: int, img_id: int) -> list:
    payload_size = mtu - HEADER_SIZE
    total = math.ceil(len(data) / payload_size)
    frags = []
    for i in range(total):
        chunk = data[i * payload_size : (i + 1) * payload_size]
        header = struct.pack(">BHH", img_id & 0xFF, i, total)
        frags.append(header + chunk)
    return frags


def parse_header(pkt: bytes) -> tuple:
    """Retorna (img_id, seq_num, total_frags)."""
    img_id, seq_num, total = struct.unpack(">BHH", pkt[:HEADER_SIZE])
    return img_id, seq_num, total
