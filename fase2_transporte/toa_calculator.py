"""
toa_calculator.py
Calcula el Time-on-Air (ToA) teórico para parámetros LoRa dados.

Fórmula según Semtech AN1200.13 "LoRa Modem Designer's Guide".

Uso:
    python fase2/toa_calculator.py --sf 7 --bw 500 --payload 255 --cr 1
    python fase2/toa_calculator.py --sf 9 --bw 125 --payload 115 --cr 1
    python fase2/toa_calculator.py --preset mplr
    python fase2/toa_calculator.py --preset arq
"""

import argparse
import math


PRESETS = {
    "mplr": dict(sf=7,  bw_khz=500, payload=255, cr=1, preamble=8, crc=True,  ih=False, ldr=False),
    "arq":  dict(sf=9,  bw_khz=125, payload=115, cr=1, preamble=8, crc=True,  ih=False, ldr=False),
}


def toa(sf: int, bw_khz: float, payload_bytes: int, cr: int = 1,
        preamble: int = 8, crc: bool = True, ih: bool = False, ldr: bool = None) -> float:
    """
    Retorna Time-on-Air en segundos.

    sf           : Spreading Factor (7-12)
    bw_khz       : Ancho de banda en kHz (125, 250, 500)
    payload_bytes: Bytes de payload (incluyendo header de fragmentación)
    cr           : Coding Rate extra (1=4/5, 2=4/6, 3=4/7, 4=4/8)
    preamble     : Número de símbolos de preámbulo
    crc          : CRC habilitado
    ih           : Implicit Header mode
    ldr          : Low Data Rate Optimization (None = auto: True si SF≥11 y BW=125)
    """
    if ldr is None:
        ldr = (sf >= 11 and bw_khz == 125)

    bw_hz = bw_khz * 1e3

    # Duración de un símbolo
    t_sym = (2 ** sf) / bw_hz

    # Preámbulo
    t_preamble = (preamble + 4.25) * t_sym

    # Número de símbolos de payload
    crc_val = 1 if crc else 0
    ih_val  = 0 if ih else 1
    ldr_val = 1 if ldr else 0

    num = 8 * payload_bytes - 4 * sf + 28 + 16 * crc_val - 20 * (1 - ih_val)
    den = 4 * (sf - 2 * ldr_val)
    n_sym_payload = 8 + max(math.ceil(num / den) * (cr + 4), 0)

    t_payload = n_sym_payload * t_sym
    return t_preamble + t_payload


def print_summary(label: str, sf: int, bw_khz: float, payload: int, **kwargs):
    t = toa(sf, bw_khz, payload, **kwargs)
    cr_num = kwargs.get("cr", 1)
    print(f"\n{'-'*50}")
    print(f"  Configuración : {label}")
    print(f"  SF{sf} / BW={bw_khz} kHz / CR=4/{cr_num+4} / {payload}B payload")
    print(f"  ToA           : {t*1000:.1f} ms  ({t:.4f} s)")
    print(f"  Throughput    : {payload/t:.1f} B/s  ({payload*8/t:.0f} bps)")
    duty_1pct_max_tx = 0.01 * 3600 / t   # paquetes/hora al 1% duty cycle
    print(f"  Máx paquetes/h (duty 1%) : {duty_1pct_max_tx:.0f}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Calculadora de Time-on-Air LoRa")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--preset", choices=list(PRESETS), help="Usar configuración predefinida")
    p.add_argument("--sf",      type=int,   default=7,   help="Spreading Factor")
    p.add_argument("--bw",      type=float, default=500, help="Ancho de banda en kHz")
    p.add_argument("--payload", type=int,   default=255, help="Bytes de payload")
    p.add_argument("--cr",      type=int,   default=1,   help="CR extra (1=4/5)")
    p.add_argument("--preamble",type=int,   default=8)
    p.add_argument("--all",     action="store_true",     help="Mostrar todos los presets")
    args = p.parse_args()

    if args.all or (args.preset is None and args.sf == 7):
        for name, cfg in PRESETS.items():
            cfg2 = dict(cfg)
            pl = cfg2.pop("payload")
            sf = cfg2.pop("sf")
            bw = cfg2.pop("bw_khz")
            print_summary(name.upper(), sf=sf, bw_khz=bw, payload=pl, **cfg2)
    elif args.preset:
        cfg = dict(PRESETS[args.preset])
        pl  = cfg.pop("payload")
        sf  = cfg.pop("sf")
        bw  = cfg.pop("bw_khz")
        print_summary(args.preset.upper(), sf=sf, bw_khz=bw, payload=pl, **cfg)
    else:
        print_summary("CUSTOM", args.sf, args.bw, args.payload,
                      cr=args.cr, preamble=args.preamble)

    print()
