# Test pareado de Wilcoxon — MPLR vs ARQ (iteraciones intercaladas)

Emparejamiento por (Distancia, Modo_Distancia, Metodo, Antena, Iteracion). Tamaño de efecto: correlación rango-biserial pareada (r). Motor: pingouin.

## Global (todas las celdas físicas)

### Latencia total  (MPLR vs ARQ, pares = 250, no nulos = 250)
Medianas — MPLR = 22.962, ARQ = 26.145; mediana de la diferencia (MPLR−ARQ) = -4.679.
Supuesto (assumption_checks.py) — normalidad de las diferencias: Data do not appear normally distributed (W = 0.785, p = 0.000) Consider non-parametric alternative or transformation
**APA** — Una prueba de Wilcoxon de rangos con signo para muestras relacionadas indicó que la latencia total difiere significativamente entre MPLR y ARQ, $W = 2417.0$, $p <.001$, $r = -0.85$ (efecto grande), CLES = 0.40, $N = 250$.

### PDR  (MPLR vs ARQ, pares = 250, no nulos = 18)
Medianas — MPLR = 100.000, ARQ = 100.000; mediana de la diferencia (MPLR−ARQ) = 0.000.
Supuesto (assumption_checks.py) — normalidad de las diferencias: Data do not appear normally distributed (W = 0.159, p = 0.000) Consider non-parametric alternative or transformation
**APA** — Una prueba de Wilcoxon de rangos con signo para muestras relacionadas indicó que la pdr no difiere significativamente entre MPLR y ARQ, $W = 71.0$, $p = 0.541$, $r = 0.17$ (efecto pequeño), CLES = 0.49, $N = 18$.

### Throughput TX  (MPLR vs ARQ, pares = 250, no nulos = 250)
Medianas — MPLR = 338.900, ARQ = 274.700; mediana de la diferencia (MPLR−ARQ) = 31.150.
Supuesto (assumption_checks.py) — normalidad de las diferencias: Data do not appear normally distributed (W = 0.892, p = 0.000) Consider non-parametric alternative or transformation
**APA** — Una prueba de Wilcoxon de rangos con signo para muestras relacionadas indicó que la throughput tx difiere significativamente entre MPLR y ARQ, $W = 2722.5$, $p <.001$, $r = 0.83$ (efecto grande), CLES = 0.63, $N = 250$.

## Distancia = 2.5km

### Latencia total  (MPLR vs ARQ, pares = 100, no nulos = 100)
Medianas — MPLR = 24.465, ARQ = 37.093; mediana de la diferencia (MPLR−ARQ) = -5.263.
Supuesto (assumption_checks.py) — normalidad de las diferencias: Data do not appear normally distributed (W = 0.922, p = 0.000) Consider non-parametric alternative or transformation
**APA** — Una prueba de Wilcoxon de rangos con signo para muestras relacionadas indicó que la latencia total difiere significativamente entre MPLR y ARQ, $W = 786.0$, $p <.001$, $r = -0.69$ (efecto grande), CLES = 0.37, $N = 100$.

### PDR  (MPLR vs ARQ, pares = 100, no nulos = 18)
Medianas — MPLR = 100.000, ARQ = 100.000; mediana de la diferencia (MPLR−ARQ) = 0.000.
Supuesto (assumption_checks.py) — normalidad de las diferencias: Data do not appear normally distributed (W = 0.301, p = 0.000) Consider non-parametric alternative or transformation
**APA** — Una prueba de Wilcoxon de rangos con signo para muestras relacionadas indicó que la pdr no difiere significativamente entre MPLR y ARQ, $W = 71.0$, $p = 0.541$, $r = 0.17$ (efecto pequeño), CLES = 0.49, $N = 18$.

### Throughput TX  (MPLR vs ARQ, pares = 100, no nulos = 100)
Medianas — MPLR = 273.350, ARQ = 255.700; mediana de la diferencia (MPLR−ARQ) = 26.700.
Supuesto (assumption_checks.py) — normalidad de las diferencias: Data do not appear normally distributed (W = 0.892, p = 0.000) Consider non-parametric alternative or transformation
**APA** — Una prueba de Wilcoxon de rangos con signo para muestras relacionadas indicó que la throughput tx difiere significativamente entre MPLR y ARQ, $W = 1040.5$, $p <.001$, $r = 0.59$ (efecto grande), CLES = 0.64, $N = 100$.

## Distancia = 260m

### Latencia total  (MPLR vs ARQ, pares = 150, no nulos = 150)
Medianas — MPLR = 17.155, ARQ = 25.393; mediana de la diferencia (MPLR−ARQ) = -4.402.
Supuesto (assumption_checks.py) — normalidad de las diferencias: Data do not appear normally distributed (W = 0.579, p = 0.000) Consider non-parametric alternative or transformation
**APA** — Una prueba de Wilcoxon de rangos con signo para muestras relacionadas indicó que la latencia total difiere significativamente entre MPLR y ARQ, $W = 82.0$, $p <.001$, $r = -0.99$ (efecto grande), CLES = 0.36, $N = 150$.

### PDR  (MPLR vs ARQ, pares = 150, no nulos = 0)
Medianas — MPLR = 100.000, ARQ = 100.000; mediana de la diferencia (MPLR−ARQ) = 0.000.
Supuesto — Shapiro-Wilk de las diferencias: W = 1.000, p = 1.000 (compatible con normal); se usa Wilcoxon (no paramétrico pareado).
Todas las diferencias son nulas: protocolos idénticos en esta métrica; el test de Wilcoxon no es aplicable.

### Throughput TX  (MPLR vs ARQ, pares = 150, no nulos = 150)
Medianas — MPLR = 935.250, ARQ = 746.950; mediana de la diferencia (MPLR−ARQ) = 146.200.
Supuesto (assumption_checks.py) — normalidad de las diferencias: Data do not appear normally distributed (W = 0.808, p = 0.000) Consider non-parametric alternative or transformation
**APA** — Una prueba de Wilcoxon de rangos con signo para muestras relacionadas indicó que la throughput tx difiere significativamente entre MPLR y ARQ, $W = 150.0$, $p <.001$, $r = 0.97$ (efecto grande), CLES = 0.74, $N = 150$.