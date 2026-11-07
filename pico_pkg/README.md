# TikCurator en Raspberry Pi Pico W

Web de curación de vídeos TikTok servida **por la propia Pico**, con el
estado y los MP4 guardados en una microSD por SPI. El navegador mezcla el
estado y filtra por keyword; la Pico solo sirve ficheros y apunta cambios.

```
┌──────────────────────────────┐        HTTP/LAN        ┌─────────────────────────┐
│  Móvil / PC (navegador)      │  ◄──────────────────►  │  Raspberry Pi Pico W    │
│  - mezcla state + changes    │                        │  - microdot (HTTP)      │
│  - filtra por keyword        │                        │  - state.jsonl          │
│  - 3 iframes como máximo     │                        │  - changes.jsonl        │
│  - pinta views/likes         │                        │  - meta.jsonl           │
└──────────────────────────────┘                        │  - microSD: videos/     │
                                                        └─────────────────────────┘
```

## Contenido

```
pico_pkg/
├── boot.py               WiFi (o modo AP de emergencia)
├── main.py               servidor HTTP + API
├── secrets.example.py    copiar a secrets.py y rellenar
├── lib/
│   ├── microdot.py       servidor HTTP (v2.3)
│   └── sdcard.py         driver SPI de microSD (micropython-lib)
├── www/
│   ├── index.html
│   ├── app.js
│   └── style.css
├── migracion/
│   ├── migrate_to_pico.py    genera state.jsonl y los planes desde los 6 JSON
│   └── migration_report.json auditoría de la migración
├── transfer_to_pico.py   sube estado + MP4 desde la Pi 4 por LAN
├── descubrir_pico.py     busca la IP de la Pico en la red
├── transferir.sh         atajo: descubrir + transferir
└── README.md
```

## 1. Cableado del lector microSD (SPI0)

| Lector | Pico W |
|---|---|
| VCC | **3V3(OUT)** (pin 36) — nunca 5 V |
| GND | GND |
| SCK / CLK | GP18 |
| MOSI / DI | GP19 |
| MISO / DO | GP16 |
| CS | GP17 |

La tarjeta (Kingston 16 GB) debe estar en **FAT32**:

```bash
# Linux (elige el dispositivo correcto con lsblk)
sudo mkfs.vfat -F 32 -n TIKCURATOR /dev/sdX1
```

> **Alimentación:** el módulo SD y el WiFi de la Pico pueden coincidir en
> picos de consumo. Alimenta la Pico por USB con una fuente decente y el
> lector desde `3V3(OUT)`; si aparecen reinicios al escribir, usa una
> fuente de 3,3 V aparte para el lector (con GND común).

## 2. Firmware

1. Graba **MicroPython ≥ 1.23 para Pico W** (UF2 `rp2-pico-w-latest.uf2`).
2. Copia al sistema de ficheros de la Pico:

```bash
mpremote mkdir :lib
mpremote mkdir :www
mpremote cp lib/microdot.py :lib/microdot.py
mpremote cp lib/sdcard.py   :lib/sdcard.py
mpremote cp boot.py         :boot.py
mpremote cp main.py         :main.py
mpremote cp www/index.html  :www/index.html
mpremote cp www/app.js      :www/app.js
mpremote cp www/style.css   :www/style.css
mpremote cp secrets.example.py :secrets.py
```

3. Edita `secrets.py` con tu WiFi:

```python
WIFI_SSID = "MI_WIFI"
WIFI_PASS = "MI_CLAVE"
```

Si lo dejas vacío, la Pico crea la red **TikCurator** (clave
`tikcurator123`) y la web queda en <http://192.168.4.1/>.

4. Reinicia. En el REPL verás la IP:

```
WiFi OK: 192.168.1.50
Web:     http://192.168.1.50/
```

## 3. Transferir estado y vídeos

Desde la Pi 4 (o cualquier equipo con los ficheros):

```bash
./transferir.sh                      # busca la Pico en la LAN y transfiere
./transferir.sh 192.168.1.50         # o indica la IP a mano
```

El buscador (`descubrir_pico.py`) prueba `/api/health` en el puerto 80 de
toda la red local y también en `192.168.4.1` (modo AP de la Pico).

La transferencia:

- Sube `state.jsonl` (2 230 registros), lo compacta y sube `meta.jsonl`.
- Sube los **242 MP4 (1,10 GB)** del plan, saltando los que ya estén con
  el mismo tamaño. Reanudable.
- Verifica tamaños al final y escribe `unmatched_map.json` con los 10 MP4
  que no se pudieron emparejar por título (se guardan como `u0001.mp4`…).

También se puede llamar directamente:

```bash
python3 transfer_to_pico.py --host 192.168.1.50
python3 transfer_to_pico.py --host 192.168.1.50 --dry-run
python3 transfer_to_pico.py --host 192.168.1.50 --only state
python3 transfer_to_pico.py --host 192.168.1.50 --only videos
python3 transfer_to_pico.py --host 192.168.1.50 --skip-verify
```

## 4. API

| Método | Ruta | Función |
|---|---|---|
| GET | `/` | UI |
| GET | `/api/state` | `state.jsonl` (NDJSON) |
| GET | `/api/changes` | `changes.jsonl` |
| GET | `/api/meta` | `meta.jsonl` |
| GET | `/api/health` | espacio libre, tamaños y nº de MP4 |
| GET | `/api/videos` | lista `{"id","size"}` por línea |
| GET | `/api/unmatched` | lista de MP4 sin emparejar |
| POST | `/api/changes` | añade registro(s) al log de cambios |
| PUT | `/api/state` | sube estado compactado a `state.tmp` |
| POST | `/api/compact` | confirma `state.tmp` y vacía `changes.jsonl` |
| PUT | `/api/meta` | sube `meta.tmp` |
| POST | `/api/commit-meta` | confirma `meta.tmp` |
| GET/PUT/DELETE | `/api/videos/<id>.mp4` | descarga / sube / borra |
| GET/PUT | `/api/unmatched/<n>.mp4` | ídem para no emparejados |

Formatos:

```json
{"id":"7677377348949347615","keywords":"KaiCenat,Pereira","status":"new","views":22900,"likes":118}
```

Estados: `new`, `pending`, `approved`, `rejected`, `uploaded`, `error`.

## 5. Comportamiento de la UI

- **Solo Nuevo** activo → solo `status == "new"`.
- **Solo Nuevo** desactivado → todos menos `uploaded` (incluye `error`
  para poder reintentar).
- Filtro por keyword con el `<select>` (los 76 vídeos que están en varias
  keywords aparecen en todas ellas).
- Orden por views descendente.
- **Máximo 3 iframes**: al pulsar Subir/Descartar/Pendiente se destruye
  ese reproductor y entra el siguiente del filtro actual.
- **Abrir JSON** abre el estado global embellecido en otra pestaña.
- **Guardar** compacta `state.jsonl + changes.jsonl` en `state.jsonl`.
  Los cambios ya se guardan al pulsar cada botón; Guardar solo compacta.
- Corte de luz: `state.tmp` se descarta al arrancar; si la última línea de
  `changes.jsonl` queda a medias, el navegador la ignora. `state.bak.jsonl`
  conserva la versión anterior.

## 6. Qué hace y qué no hace la Pico

| Tarea | Pico W |
|---|---|
| Servir la web y el estado | ✅ |
| Guardar MP4 en la microSD | ✅ |
| Filtrar y curar desde el móvil/PC | ✅ |
| Scraper TikTok con navegador (Playwright/Chromium) | ❌ |
| Descargar con yt-dlp / ffmpeg | ❌ |
| Subir a YouTube con Playwright | ❌ |

La Pico W tiene 264 KB de RAM y no ejecuta Linux. Playwright, Chromium,
yt-dlp y ffmpeg no caben en ese hardware, así que **el scraper, la
descarga y la subida a YouTube necesitan un host Linux** (la Pi 4, otro
equipo o un VPS) que hable con esta misma API.

Las 224 aprobadas ya están descargadas y viajan en esta transferencia; la
Pico puede custodiar la cola y el calendario, pero la subida efectiva a
YouTube tiene que ejecutarla un Linux.

## 7. Estado migrado (verificado)

| Concepto | Valor |
|---|---|
| Registros origen | 2 319 |
| IDs únicos | 2 230 |
| Duplicados entre keywords | 89 |
| `new` | 1 635 |
| `pending` | 10 |
| `approved` | 224 |
| `rejected` | 254 |
| `uploaded` | 104 |
| `error` | 3 |
| MP4 | 243 |
| MP4 emparejados | 233 (226 exactos + 6 en otra keyword + 1 fuzzy) |
| Duplicado idéntico omitido | 1 |
| MP4 sin emparejar | 10 (preservados en `videos/unmatched/`) |
| A transferir | 242 (1,10 GB) |

Red de seguridad: el estado completo antiguo está en GitHub, commit
`26007ee` de `Pijuelas/Scraper-TikTok`.
