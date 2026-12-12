# Incidente simulado: errores y latencia en el backend

**30 de noviembre de 2026 · hora peninsular (UTC+1; los logs van en UTC).** Fallo provocado en el **backend** con `scripts/fallos.sh activar 0.4 1200` (40 % de errores y 1200 ms de latencia), con tráfico constante de `scripts/carga.sh`.

**1. Estado normal (17:30).** Unas 7 peticiones/s, 0 % de 5xx, p95 de 22 ms y ninguna alerta ([captura](02-golden-signals-normal.png)).

**2. Inyección: 17:31:17.**

**3. Detección.** La primera alerta fue `HighLatency` del backend y la primera crítica, `HighErrorRate`. Saltaron en los dos servicios, porque el frontend devuelve los errores y la latencia del backend.

| Alerta (primer servicio) | Supera el umbral | Se activa (`firing`) | Llega al webhook | Desde la inyección |
|---|---|---|---|---|
| `HighLatency` (backend) | 17:31:42 | 17:32:42 | 17:32:52 | 85 s hasta activarse, **95 s** hasta el aviso |
| `HighErrorRate` (ambos) | 17:32:22 | 17:33:22 | 17:33:32 | 125 s hasta activarse, **135 s** hasta el aviso |

Cambiaron los paneles de **latencia** y **errores**. A las 17:34 marcaban un 20,8 % de 5xx y un p95 de 1,45 s. El tráfico bajó de 7 a 4,5 peticiones/s, porque cada vuelta del script de carga tarda más ([dashboard](05-golden-signals-incidente.png), [Prometheus](03-alerta-prometheus.png), [Alertmanager](04-alerta-alertmanager.png)). Antes de desactivar el fallo, los 5xx eran del 40 % en los dos servicios.

**4. Localización.** Traza **`a2c1f4db9dfb973aa4937db6ff0459a3`**, `GET /api/rooms/{aula_id}`, de 1209,5 ms. Pasa por frontend y backend. El span en ERROR más profundo, **`fallo_simulado` del backend**, dura **1200,4 ms (el 99,2 %)**. El frontend solo propaga el error y la base de datos no llega a consultarse ([cascada](09-traza-jaeger.png)).

**5. Causa.** Se filtraron los [errores en Loki](06-loki-errores.png) y, desde [este log](07-log-enlace-traza.png), **Ver traza en Jaeger** abrió [esa misma traza](08-salto-log-traza.png):

```json
{"ts":"2026-11-30T16:33:41.514+00:00","level":"error","service":"backend","msg":"Fallo simulado en el backend: ERROR_RATE y LATENCY_MS activos","trace_id":"a2c1f4db9dfb973aa4937db6ff0459a3","span_id":"811e6b0b52bce422","error_type":"SimulatedFailureError","error_rate":0.4,"latency_ms":1200}
```

**6. Recuperación: 17:40:12**, con `scripts/fallos.sh desactivar` y sin reiniciar nada. El fallo estuvo activo 8 min 55 s. Se mantuvo a propósito para hacer las capturas, así que **no mide lo que se tardó en diagnosticarlo**. `HighErrorRate` se resolvió a las 17:44:12 (backend) y a las 17:44:22 (frontend); `HighLatency`, en ambos, a las 17:44:52, **4 min 40 s** después de desactivarlo. El último aviso llegó a las 17:45:02. La demora se debe a la ventana de 5 min, que aún incluía peticiones fallidas ([dashboard](10-golden-signals-recuperado.png)).

**Mejoras para detectarlo antes**

1. **Alertas por consumo del margen de error con dos ventanas** (1 y 5 min). La corta detecta antes los fallos graves y deja de cumplirse antes tras el arreglo; la larga evita avisos por picos breves.
2. **Una regla de Loki sobre los logs de error del backend**, para avisar sin esperar a que el 5 % de 5 minutos sean errores.
3. **Agrupar o inhibir las alertas del frontend cuando la causa es el backend.** Este único fallo generó cuatro avisos.
4. **Más límites en el histograma entre 1 y 1,5 s.** El p95 de 1,45 s es una estimación dentro de ese tramo; la latencia inyectada era de 1,2 s.
