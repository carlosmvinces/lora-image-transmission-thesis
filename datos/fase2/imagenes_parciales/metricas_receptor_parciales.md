# Métricas objetivas en el receptor — imágenes con pérdida (Fase 2)

> Datos reales sobre las imágenes reensambladas que guarda `maestro_receptor.py`. Referencia = imagen original sin comprimir `imagenes/normalizado/AL_im1.jpeg` (480×320 RGB). Todas las pérdidas ocurrieron a **2.5 km**. Generado por `analizar_parciales.py`.

## 1. Régimen sin pérdida (contexto)

De las **500** transmisiones, **481 (96.2 %)** llegaron con PDR = 100 % y resultaron **idénticas bit a bit** (SHA-256) al archivo transmitido. Su PSNR/SSIM coincide, por construcción, con la compresión de Fase 1:

| Método | PSNR completa (dB) | SSIM completa |
|---|---|---|
| jpeg | 26.02 | 0.7179 |
| webp | 28.33 | 0.8279 |
| roiHSV | 21.98 | 0.2795 |
| roiIA | 22.27 | 0.3145 |

> El SSIM de roiHSV/roiIA es bajo **por diseño** (vacían el fondo), no por baja calidad; el SSIM full-frame absoluto no es comparable entre métodos.

## 2. Régimen con pérdida — 19 transmisiones parciales

- **Decodifican (degradadas):** 15/19
- **Irrecuperables (no decodifican):** 4/19
- Por protocolo (decodifican / total): ARQ 7/8, MPLR 8/11

### Tabla detallada por caso

`Frags` = recibidos/esperados. ΔPSNR y ΔSSIM = diferencia respecto a la versión **completa del mismo método** (aísla el daño del transporte del nivel de compresión). «—» = no decodifica (calidad indefinida).

| # | Método | Protocolo | Frags | PDR (%) | Decodifica | PSNR (dB) | SSIM | ΔPSNR | ΔSSIM |
|---|---|---|---|---|---|---|---|---|---|
| 1 | jpeg | ARQ | 69/70 | 98.57 | Sí | 15.29 | 0.1575 | -10.73 | -0.5603 |
| 2 | jpeg | MPLR | 68/70 | 97.14 | Sí | 16.74 | 0.2321 | -9.28 | -0.4858 |
| 3 | roiHSV | ARQ | 12/18 | 66.67 | Sí | 20.74 | 0.2659 | -1.23 | -0.0136 |
| 4 | roiIA | ARQ | 2/28 | 7.14 | No | — | — | — | — |
| 5 | roiIA | ARQ | 7/28 | 25.00 | Sí | 17.60 | 0.2409 | -4.66 | -0.0735 |
| 6 | roiIA | ARQ | 15/28 | 53.57 | Sí | 19.92 | 0.2733 | -2.34 | -0.0412 |
| 7 | roiIA | ARQ | 16/28 | 57.14 | Sí | 19.61 | 0.2782 | -2.66 | -0.0362 |
| 8 | roiIA | ARQ | 21/28 | 75.00 | Sí | 20.78 | 0.2996 | -1.49 | -0.0148 |
| 9 | roiIA | MPLR | 11/12 | 91.67 | Sí | 17.32 | 0.2343 | -4.95 | -0.0801 |
| 10 | roiIA | MPLR | 20/28 | 71.43 | No | — | — | — | — |
| 11 | roiIA | MPLR | 24/28 | 85.71 | No | — | — | — | — |
| 12 | roiIA | MPLR | 27/28 | 96.43 | No | — | — | — | — |
| 13 | roiIA | MPLR | 27/28 | 96.43 | Sí | 19.35 | 0.2656 | -2.92 | -0.0489 |
| 14 | webp | ARQ | 82/83 | 98.80 | Sí | 23.65 | 0.7026 | -4.69 | -0.1253 |
| 15 | webp | MPLR | 74/83 | 89.16 | Sí | 14.73 | 0.1835 | -13.60 | -0.6444 |
| 16 | webp | MPLR | 81/83 | 97.59 | Sí | 15.72 | 0.3415 | -12.61 | -0.4864 |
| 17 | webp | MPLR | 82/83 | 98.80 | Sí | 22.14 | 0.6452 | -6.19 | -0.1827 |
| 18 | webp | MPLR | 82/83 | 98.80 | Sí | 19.65 | 0.5362 | -8.68 | -0.2917 |
| 19 | webp | MPLR | 82/83 | 98.80 | Sí | 15.73 | 0.2916 | -12.60 | -0.5363 |

## 3. Lectura honesta de estos números

- **Métrica gobernante = decodificabilidad/PDR**, no la calidad continua: el bitstream comprimido es bimodal (perfecto o roto), no se degrada gradualmente.
- **PSNR/SSIM por caso = ilustración, no estadística:** n=19 (≤3 por celda método×protocolo) no admite medias con inferencia.
- **jpeg/webp:** PSNR/SSIM full-frame y sus Δ son directamente interpretables.
- **roiHSV/roiIA:** el full-frame **satura** (fondo vacío) y subestima el daño; un ΔSSIM ~0 no significa «sin daño». La métrica rigurosa aquí es **SSIM_ROI** (como Fase 1), pendiente de calcular sobre la región de interés.
- Estos 19 son la degradación **residual tras agotar las retransmisiones** del protocolo, no «lo que la pérdida hace» en general.
- **Limitación:** una sola imagen (AL_im1); los valores dependen de ese contenido y no se generalizan.
