# SmartCampus · Observabilidad integral

Práctica 2 de Despliegue y Monitorización en la Nube. Añade métricas, logs y trazas, enlazados entre sí y con alertas, a **SmartCampus**, la aplicación de gestión de aulas y reservas de la Práctica 1. Todo se levanta con Docker Compose.

## Aplicación de partida

El enunciado menciona una aplicación de gestión de citas médicas, pero permite partir de la aplicación propia de la Práctica 1. **Se usa SmartCampus porque es la aplicación que se desplegó en la Práctica 1** (frontend, backend REST y PostgreSQL, con Docker Compose y Kubernetes). Se mantiene su modelo de datos (aulas y reservas) y se le añade la observabilidad que pide esta práctica; el único cambio de arquitectura es el frontend, explicado en [Arquitectura](#arquitectura).

## Cómo lanzar el entorno

Requisitos: Docker con Compose v2, unos 1,5 GB de RAM libres y los puertos de la tabla sin usar.

```bash
docker compose up -d --build
docker compose ps               # todo en running; los healthchecks, en healthy
```

Arranca **sin pasos manuales**: no hace falta crear el `.env`. Cada variable tiene en `docker-compose.yml` un valor por defecto de ejemplo, el mismo que en `.env.example`. Para cambiar alguno, `cp .env.example .env` y editarlo; el `.env` tiene prioridad. El `.env` no se entrega. `.env.example` solo lleva valores de ejemplo, ningún secreto real. Para borrarlo todo, también los datos: `docker compose down -v`.

| Servicio | Dirección | Uso |
|---|---|---|
| Aplicación (frontend) | http://localhost:8080 | Entrada, web y `/metrics` |
| Backend | http://localhost:8082 | API, `/metrics` y fallos simulados |
| Grafana | http://localhost:3000 | Usuario `admin`, contraseña `ejemplo-local-grafana` (o `GRAFANA_ADMIN_*` del `.env`) |
| Prometheus | http://localhost:9090 | Targets, reglas y alertas |
| Alertmanager | http://localhost:9093 | Alertas recibidas |
| Receptor de alertas | http://localhost:9000/alerts | Avisos entregados por Alertmanager |
| Loki | http://localhost:3100 | API de logs (no tiene web) |
| Jaeger | http://localhost:16686 | Trazas |
| OTLP HTTP / gRPC | 4318 / 4317 | Entrada de trazas |
| Fluent Bit | 24224 | Entrada de logs desde Docker |

Se usan los puertos del enunciado, más el 8082, el 9000 y el 24224. Todos se publican **solo en `127.0.0.1`**. node-exporter y cAdvisor no publican puertos.

## Arquitectura

```
cliente ──► frontend (8080) ──HTTP──► backend (8082) ──SQL──► PostgreSQL

Métricas  frontend, backend, node-exporter, cAdvisor y Prometheus ──► Prometheus ──► Alertmanager ──► receptor local
Logs      stdout (JSON) ──► driver fluentd de Docker ──► Fluent Bit ──► Loki
Trazas    OpenTelemetry ──OTLP/HTTP──► Jaeger v2
          Grafana consulta Prometheus, Loki y Jaeger, y enlaza cada log con su traza
```

- **frontend** (FastAPI + httpx): sirve la web y reenvía `/api/...` al backend. En la Práctica 1 era un nginx. Se cambió porque nginx no generaba trazas, logs JSON con `trace_id` ni métricas por ruta, y sin eso la traza no pasaría por dos servicios de la aplicación.
- **backend** (FastAPI + SQLAlchemy): API de aulas y reservas.
- **database** (PostgreSQL 18): está en una red a la que el frontend no llega.

```
docker-compose.yml   .env.example   README.md
app/                 backend, frontend, alert-webhook y comun (observabilidad compartida)
database/            tablas y datos de ejemplo (ficticios)
prometheus/          prometheus.yml y alert.rules.yml
alertmanager/        alertmanager.yml
fluent-bit/          fluent-bit.conf y parsers.conf
loki/                loki.yml
grafana/             provisioning (fuentes de datos y dashboards) y dashboard en JSON
scripts/             carga.sh (tráfico) y fallos.sh (fallos simulados)
docs/                incidente.md y capturas
```

## Qué se monitoriza

### Métricas

| Métrica | Tipo | Etiquetas | Origen |
|---|---|---|---|
| `http_requests_total` | Counter | `method`, `route`, `status` | frontend y backend |
| `http_request_duration_seconds` | Histogram | `method`, `route` | frontend y backend |
| `smartcampus_http_requests_in_progress` | Gauge | ninguna | frontend y backend |
| `smartcampus_bookings_created_total` | Counter | ninguna | backend (negocio) |
| `smartcampus_bookings_rejected_total` | Counter | `reason` (3 valores) | backend (negocio) |
| `node_*` | | | node-exporter (equipo) |
| `container_*` | | | cAdvisor (contenedores de este proyecto) |

Prometheus lee cinco targets cada 10 s: frontend, backend, Prometheus, node-exporter y cAdvisor. `/health` y `/metrics` no cuentan como tráfico: son peticiones muy rápidas y constantes, y mejorarían el objetivo de servicio sin que ningún usuario lo notara.

El dashboard **SmartCampus · Golden Signals** es la página de inicio de Grafana. Tiene una variable `Servicio` y muestra el estado y el objetivo de servicio, la latencia (p50, p95 y p99), el tráfico, los errores, la saturación y los logs. Los umbrales de los paneles de errores 5xx, p95 y memoria coinciden con los de sus alertas.

### Logs

Los servicios de la aplicación escriben una línea JSON por evento, con `ts`, `level`, `service`, `msg`, `trace_id` y `span_id`. Cuando procede, añaden `method`, `route`, `status` y `duration_ms`. Consultas útiles en Grafana → Explore → Loki:

```logql
{app="smartcampus"} | json level="level" | level="error"
{app="smartcampus"} |= "<trace_id>"
sum by (service) (rate({app="smartcampus"} | json level="level", service="service" | level="error" [5m]))
```

**Datos personales.** El dato personal de la aplicación es `usuario`, el autor de la reserva. No se escribe en logs, métricas ni spans:

- Los campos extra de un log salen de una **lista cerrada**; cualquier otro se descarta.
- No se registran el cuerpo de la petición, la URL completa ni la IP. El log de acceso de uvicorn está apagado.
- De una excepción no controlada se guardan el tipo y las líneas de código, no el mensaje. Además, SQLAlchemy oculta los valores de las consultas en sus errores (`hide_parameters`).
- Las trazas guardan el SQL con parámetros (`%(usuario)s`), nunca con sus valores.

### Trazas

- **Automáticas**: `opentelemetry-instrument` instrumenta FastAPI, httpx (que propaga `traceparent`) y psycopg. Los `service.name` son `frontend` y `backend`.
- **Manuales**: `reserva.crear`, con los atributos `room.id`, `booking.date`, `booking.id` y `booking.result`. Durante una simulación también aparece `fallo_simulado`, con `fault.error_rate` y `fault.latency_ms`.
- **Errores**: las excepciones llevan `record_exception` y estado ERROR. Un rechazo de negocio (400, 404 o 409) es un resultado normal y no marca error en `reserva.crear`. La instrumentación de httpx sí marca en ERROR su propia llamada ante cualquier 4xx.

### Correlación

El formato de log toma el `trace_id` del span activo, así que coincide con el de Jaeger. La fuente de datos de Loki (`grafana/provisioning/datasources/datasources.yml`) tiene el *derived field* `TraceID`. Para usarlo, abre un log de error y pulsa **Ver traza en Jaeger**.

## Alertas

| Alerta | Condición | `for` | Severidad | Por qué |
|---|---|---|---|---|
| `AppDown` | `up == 0` en frontend o backend | 1 min | critical | Sin el servicio, no hay aplicación |
| `HighErrorRate` | Más del 5 % de 5xx en 5 min | 1 min | critical | Lo nota el usuario |
| `HighLatency` | p95 por encima de 500 ms en 5 min | 1 min | warning | El mismo umbral que el objetivo de servicio |
| `HighMemoryUsage` | Memoria por encima del 85 % de `mem_limit` | 5 min | warning | Avisa antes de que el sistema cierre el contenedor |

- Tres de las cuatro miden **lo que nota el usuario**. La de memoria avisa de una posible causa: dura más (`for: 5m`) y solo es `warning`.
- `HighErrorRate` exige un tráfico mínimo (0,05 peticiones/s), para que un único error de madrugada no dispare un aviso crítico.
- Todas llevan `summary` y `runbook`, que indica qué mirar primero y en qué panel.
- Alertmanager agrupa por `alertname` y `service`, y también avisa cuando la alerta se resuelve. Si un servicio está caído, silencia sus alertas de errores y latencia (inhibición).
- El receptor `alert-webhook` guarda los últimos 100 avisos en memoria y los escribe como logs JSON, que también llegan a Loki. No necesita credenciales externas.

## Simular un incidente

```bash
scripts/carga.sh 900 &            # tráfico durante 15 minutos
scripts/fallos.sh activar         # 40 % de errores y 1200 ms de latencia en el backend
curl -s localhost:9090/api/v1/alerts
curl -s localhost:9000/alerts     # avisos que ha recibido el webhook
scripts/fallos.sh desactivar
```

`fallos.sh` usa `PUT /admin/faults`, que exige la cabecera `X-Fault-Token` (`FAULT_TOKEN`; sin `.env`, el valor de ejemplo `ejemplo-local-fallos`). Si se pone vacío en el `.env`, el endpoint rechaza todas las peticiones. Cambia los fallos **sin reiniciar** el backend, porque un reinicio pondría los contadores a cero. `ERROR_RATE` y `LATENCY_MS` fijan los valores iniciales (0 por defecto). El informe del incidente está en [docs/incidente.md](docs/incidente.md).

## Decisiones

### Nombres de métricas

El enunciado exige `http_requests_total` y `http_request_duration_seconds`, y también la convención `<namespace>_<nombre>_<unidad>`. Los dos nombres exigidos se mantienen **literales**: son los que comprueba la corrección y no llevan namespace propio. Las métricas propias usan el namespace `smartcampus_`. Los contadores terminan en `_total` y las duraciones se miden en segundos.

### Cardinalidad

- **Métricas**: `route` es siempre la ruta plantilla (`/rooms/{aula_id}`). Las URL que no existen se agrupan en `sin_ruta` y los métodos desconocidos en `OTRO`. Si no, cualquiera podría crear series pidiendo URL inventadas. `service` lo añade Prometheus. El edificio y el usuario no son etiquetas, porque son texto libre.
- **cAdvisor**: ve todos los contenedores del equipo. Prometheus descarta los que no llevan la etiqueta `observabilidad.stack` y elimina `id`, `name` e `image`, porque `id` cambia al recrear un contenedor.
- **Loki**: las únicas labels son `app` y `env`, las dos con valor fijo. Loki añade `service_name` por defecto, y se ha desactivado con `discover_service_name: []`. `detected_level` sí aparece en Grafana, pero es metadato estructurado: no forma parte del índice. `service`, `level` y `trace_id` van dentro del JSON y se extraen al consultar.

### Retención

| Datos | Retención | Motivo |
|---|---|---|
| Métricas | 15 días o 2 GB, lo que llegue antes | Permite comparar dos semanas. El tope de tamaño protege el disco |
| Logs | 7 días (168 h) | Ocupan más que las métricas y se usan para depurar lo reciente |
| Trazas | En memoria, hasta reiniciar Jaeger | Basta en desarrollo. En producción haría falta almacenamiento persistente |

En Loki, `retention_period` no borra nada por sí solo: hace falta el compactor con `retention_enabled: true`. En producción, los errores se guardarían entre 30 y 90 días para los análisis posteriores, con una regla `retention_stream`. Como esa regla filtra por labels, `level` tendría que ser una label; es aceptable porque toma muy pocos valores.

### Objetivo de servicio

**El 99 % de las peticiones, en menos de 500 ms**, medido en el frontend, que es lo que nota el usuario. El histograma tiene un límite exacto en 0,5 s, así que el dato se cuenta, no se estima:

```promql
sum(rate(http_request_duration_seconds_bucket{job="smartcampus", service="frontend", le="0.5"}[15d]))
/
sum(rate(http_request_duration_seconds_count{job="smartcampus", service="frontend"}[15d]))
```

El panel hace el mismo cálculo con los servicios y el rango de tiempo elegidos; para ver el objetivo, hay que elegir `frontend`. El margen de error es el 1 %: de cada 100.000 peticiones, 1.000 pueden tardar 500 ms o más. Este indicador **no detecta errores rápidos**, porque un 500 que responde en 10 ms cuenta como rápido. De eso se encarga `HighErrorRate`.

### Muestreo de trazas

- **Desarrollo: 100 %** (`parentbased_traceidratio` con `TRACES_SAMPLE_RATIO=1.0`). Hay poco tráfico y así se puede abrir la traza de cualquier log. Al ser *parent-based*, el backend respeta la decisión del frontend y no quedan trazas a medias.
- **Producción: muestreo de cola** en un OpenTelemetry Collector. Guardaría **todas las trazas con error o de más de 500 ms y el 10 % del resto**. El muestreo de cabeza es más barato, pero decide al empezar la petición, cuando aún no se sabe si fallará; con un 10 %, perdería 9 de cada 10 errores. A cambio, el de cola necesita memoria para retener las trazas completas mientras decide. Además, si hay varios Collectors, todos los spans de una traza tienen que llegar al mismo. El 10 % es un punto de partida, que se ajustaría según el tráfico y el coste.

### Recogida de logs

Docker envía los logs a Fluent Bit con el driver `fluentd`. La alternativa, leer `/var/lib/docker/containers`, obliga a montar una carpeta del sistema y a darle acceso a los logs de **todos** los contenedores del equipo. El driver es asíncrono, así que la aplicación arranca aunque Fluent Bit no esté listo. A cambio, si Fluent Bit está caído mucho tiempo y se llena el búfer de Docker, se pierden logs. PostgreSQL y las herramientas de observabilidad usan `json-file` con rotación y no envían sus logs a Loki.

### Seguridad

- La contraseña de Grafana no es la de fábrica (`admin`): por defecto es `ejemplo-local-grafana`, y el `.env` la sustituye. El registro de usuarios está desactivado.
- Los valores por defecto de `docker-compose.yml` son de ejemplo, como los de `.env.example`, y sirven para que el entorno arranque sin pasos manuales. No son secretos: todos los puertos se publican solo en `127.0.0.1`. Fuera del equipo local se cambian con un `.env`.
- La aplicación y el receptor de alertas no se ejecutan como root. Ningún contenedor usa `--privileged`.
- **SELinux** sigue activo. Los montajes de configuración usan `:Z`, que no cambia nada en los equipos sin SELinux. cAdvisor es la única excepción: confinado, no puede leer la API de Docker y no da métricas por contenedor. Usa `label=disable` **solo en ese contenedor**, en vez del `--privileged` de su documentación. Aun así, el acceso a la API de Docker es un permiso muy amplio, por lo que cAdvisor no publica ningún puerto.
- A node-exporter se le desactiva el colector `filesystem`, que no se usa y que SELinux bloquea.

### Versiones

Las imágenes y las dependencias directas de Python tienen la versión fijada. Tres elecciones tienen un motivo concreto:

- **Jaeger 2.20.0**, aunque hay versiones más nuevas: la [2.21.0 eliminó](https://github.com/jaegertracing/jaeger/pull/9260) `/api/services`, que usa la lista de verificación.
- **Se instrumenta psycopg, no SQLAlchemy**: la instrumentación de SQLAlchemy (0.66b2) solo admite versiones anteriores a la 2.1, y la aplicación usa la 2.1.5. No habría spans de base de datos.
- **cAdvisor se descarga de `ghcr.io`**: la versión usada no está en `gcr.io`. Desde la 0.54.0 admite el almacén de imágenes de containerd.

La imagen de Grafana ya incluye los plugins de Prometheus, Loki y Jaeger. Se desactiva la instalación automática de plugins para que el arranque no dependa de internet ni cambien las versiones.

## Lista de verificación

```bash
docker compose ps
curl -s localhost:8080/metrics | grep http_requests_total   # también en localhost:8082
curl -s localhost:9090/api/v1/targets
curl -s localhost:9090/api/v1/rules
curl -s localhost:9093/api/v2/alerts                        # durante un incidente
curl -s localhost:3100/loki/api/v1/labels
curl -s localhost:16686/api/services
curl -s -u admin:ejemplo-local-grafana localhost:3000/api/datasources
```

Las métricas, los servicios de Jaeger y las labels de Loki aparecen **tras las primeras peticiones**. Si acabas de arrancar el entorno, ejecuta antes `scripts/carga.sh 30`.

Los tests del backend no necesitan Docker ni PostgreSQL. Con Python 3.14, desde `app/backend`: `pip install -r requirements-dev.txt && pytest`.

## Capturas

| Captura | Qué muestra |
|---|---|
| [01-targets-prometheus.png](docs/01-targets-prometheus.png) | Los 5 targets de Prometheus en UP |
| [02-golden-signals-normal.png](docs/02-golden-signals-normal.png) | Golden Signals con tráfico normal |
| [03-alerta-prometheus.png](docs/03-alerta-prometheus.png) | `HighErrorRate` y `HighLatency` activas en Prometheus |
| [04-alerta-alertmanager.png](docs/04-alerta-alertmanager.png) | Las mismas alertas, recibidas en Alertmanager |
| [05-golden-signals-incidente.png](docs/05-golden-signals-incidente.png) | Golden Signals durante el incidente |
| [06-loki-errores.png](docs/06-loki-errores.png) | Explore de Loki con la consulta LogQL de errores |
| [07-log-enlace-traza.png](docs/07-log-enlace-traza.png) | Log de error con el enlace «Ver traza en Jaeger» |
| [08-salto-log-traza.png](docs/08-salto-log-traza.png) | Traza abierta en Grafana desde ese log |
| [09-traza-jaeger.png](docs/09-traza-jaeger.png) | Cascada de la misma traza en Jaeger, con frontend y backend |
| [10-golden-signals-recuperado.png](docs/10-golden-signals-recuperado.png) | Golden Signals tras la recuperación |

Las capturas 2 a 10 y `docs/incidente.md` son del mismo incidente.
