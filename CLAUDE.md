# Central web — tiendaperfecta.github.io

Los paneles públicos de Tienda Perfecta, servidos por GitHub Pages desde este
repo. Cada panel es una carpeta con su propio `index.html`.

| Carpeta | Panel | Datos |
|---|---|---|
| `pepsico/` | PepsiCo | `.github/workflows/pepsico-data.yml` (11 y 15 hs) + `override_*.json` a mano |
| `ctacte/` | Cuenta corriente | `ctacte-data.yml` (8, 10, 12, 14, 16 hs) |
| `axum/` | Axum | `axum-data.yml` (cada hora, 8–20) |
| `georgalos/` | Georgalos | `georgalos-data.yml` (cada hora) |
| `compras-georgalos/` | Compras Georgalos | `compras-georgalos-data.yml` (10:47 y 16:47, lun–sáb) con `tools/compras_georgalos.py`. Es una copia del tablero de Mariano, que lo actualizaba a mano: sus cambios de diseño no se copian solos. Objetivo del mes, kilos y códigos de Georgalos se cargan a mano en `compras-georgalos/tablas.json` |
| `pedidos/` | Pedidos | en vivo desde la web de Mariano, no guarda datos. La página la copia `mariano-copia.yml` |
| `flujo/` | Flujo de caja | `flujo-vivo.yml` + tarea de Windows 09:00 |
| `disponibilidad/` | Panel PepsiCo | pedido sugerido y recibido: `panel-pepsico-datos.yml` (8:37, 11:37, 14:37 y 17:37, lun–sáb) con `tools/panel_pepsico_datos.py`, las mismas cuentas que los scripts de Mariano, en `disponibilidad/datos/`. Objetivo, activos, camiones en camino y negados: en vivo desde la web de Mariano (los carga él a mano). `mariano-copia.yml` (cada 30 min, 8 a 21 h, lun–sáb) copia sus páginas cuando las cambia, con `tools/copiar-mariano.py`: no editar a mano `disponibilidad/` ni `pedidos/index.html`, se ajusta ese script |
| `auditoria-2026/` | Auditoría | — |
| `libros-iva/` | Libros de IVA | `libros-iva-data.yml` (cada 15 min de 8 a 21 h, lun–sáb; GitHub descarta muchas): copia cifrada de la web de Mariano (`marianozeballos-tp/libros-iva`) con el secret `LIBROS_IVA_CLAVE`. A mano o para cambiar la clave: `tools/cifrar-libros-iva.ps1` |

El panel de **Fleteros no está acá**: vive en el repo `tiendaperfecta/fleteros`
(carpeta `Documents\Panel-Fleteros`).

## Cómo está armado cada panel

Casi todos son un `index.html` autocontenido, con el CSS y el JS adentro. Las
excepciones son `axum/`, `flujo/`, `disponibilidad/` y `compras-georgalos/`,
que sí referencian archivos aparte.

De los que tienen archivos externos, **`axum/` y `pepsico/` versionan con
`?v=`**: si se les toca un asset, hay que subir ese número o el cambio no se
ve. Los autocontenidos no lo necesitan, porque el cambio viaja en el propio
`index.html`.

Los `*.json` de datos los escriben los workflows: **no se editan a mano**. La
excepción son los `override_*.json` de PepsiCo, que existen justamente para
corregir a mano.

## Probarlo local

Ya está la configuración lista: levantar el servidor `central` (puerto 8766) y
abrir `http://localhost:8766/<panel>/`.

Para medir en pantalla chica, ver las reglas generales en `~/.claude/CLAUDE.md`.

## Al publicar

Pages tarda uno o dos minutos en reconstruir después del push y el HTML se
sirve con cache. Si el cambio todavía no aparece, mirar el build antes de
tocar nada:

    gh api repos/tiendaperfecta/tiendaperfecta.github.io/pages/builds --jq '.[0] | "\(.status) \(.commit[0:7])"'
