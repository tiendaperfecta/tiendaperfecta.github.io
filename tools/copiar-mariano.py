#!/usr/bin/env python3
"""
copiar-mariano.py — Copia a la central las paginas que publica Mariano en
marianozeballos-tp/panel-pepsico, con los retoques de la central:

    index.html          -> disponibilidad/index.html     (Panel PepsiCo, tal cual)
    claude-shim.js      -> disponibilidad/claude-shim.js  (de donde lee los datos)
    pedidos/index.html  -> pedidos/index.html             (Seguimiento de pedidos: titulo,
                                                           boton para volver y datos de Mariano)

Los datos no se copian. El Panel PepsiCo lee el pedido sugerido y lo recibido de
disponibilidad/datos/ (los calcula panel_pepsico_datos.py) y lo que Mariano carga a mano, de su
web. Seguimiento de pedidos lee todo al momento de la web de Mariano.

Uso: python tools/copiar-mariano.py <clon del repo de Mariano>

Deja en disponibilidad/origen.txt el sha de cada archivo copiado, asi el workflow
mariano-copia.yml solo copia cuando Mariano publica una version nueva. Si Mariano cambia la
pagina de una forma que estos retoques ya no encuentran (o suma un archivo propio nuevo),
corta con error y no toca nada: la central sigue con la version anterior hasta que se ajuste
este script.
"""
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
WEB = "https://marianozeballos-tp.github.io/panel-pepsico/"

# archivo de Mariano -> (archivo de la central, [(texto a buscar, reemplazo)])
COPIAS = {
    "index.html": ("disponibilidad/index.html", []),
    "claude-shim.js": ("disponibilidad/claude-shim.js", [
        ("  var cargar = function (n) {\n    return fetch('datos/' + n + '.json?v=' + Date.now())",
         "  // Copia en la central: el pedido sugerido y lo recibido los calcula la central\n"
         "  // (panel-pepsico-datos.yml, en datos/); lo que Mariano carga a mano en su panel (objetivo,\n"
         "  // activos, camiones en camino, negados) se lee de su web.\n"
         "  var PROPIOS = { pedido: 1, recibido: 1 };\n"
         "  var MARIANO = '" + WEB + "datos/';\n"
         "  var cargar = function (n) {\n"
         "    return fetch((PROPIOS[n] ? 'datos/' : MARIANO) + n + '.json?v=' + Date.now())"),
    ]),
    "pedidos/index.html": ("pedidos/index.html", [
        ("<title>Pedidos PepsiCo</title>", "<title>Seguimiento de pedidos</title>"),
        ("</style>",
         "  .home { font-size: 12px; color: var(--muted); text-decoration: none; }\n"
         "  .home:hover { color: var(--fg); text-decoration: underline; }\n</style>"),
        ("    <h1>Pedidos PepsiCo</h1>",
         "    <a class=\"home\" href=\"../\">← volver a Central web</a>\n    <h1>Seguimiento de pedidos</h1>"),
        ("Copia de solo lectura del tablero Pedidos PepsiCo. Se actualiza",
         "Copia de solo lectura del tablero Pedidos PepsiCo, publicada en la central web de Tienda Perfecta. Se actualiza"),
        ("fetch('datos.json', { cache: 'no-store' })",
         "fetch('" + WEB + "pedidos/datos.json?v=' + Date.now(), { cache: 'no-store' })"),
    ]),
}
# Lo unico relativo que las copias pueden pedir: el shim, que se copia al lado.
RELATIVOS_OK = {"claude-shim.js", "../"}


def relativos(texto):
    """Archivos propios que pide la pagina (src/href/fetch sin http ni #)."""
    refs = re.findall(r"""(?:src|href)\s*=\s*["']([^"'#][^"']*)["']""", texto)
    refs += re.findall(r"""fetch\(\s*["']([^"']+)["']""", texto)
    return {r for r in refs if not re.match(r"^(https?:|data:|mailto:|tel:|//)", r)}


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    origen = Path(sys.argv[1])
    salida, problemas, shas = {}, [], []
    for fuente, (destino, cambios) in COPIAS.items():
        texto = (origen / fuente).read_text(encoding="utf-8")
        texto = texto.replace("\r\n", "\n")
        for viejo, nuevo in cambios:
            n = texto.count(viejo)
            if n != 1:
                problemas.append("%s: esperaba 1 vez y aparece %d: %r" % (fuente, n, viejo[:70]))
                continue
            texto = texto.replace(viejo, nuevo)
        nuevos = relativos(texto) - RELATIVOS_OK
        if nuevos:
            problemas.append("%s pide archivos propios que la copia no tiene: %s" % (fuente, ", ".join(sorted(nuevos))))
        if fuente == "index.html" and 'src="claude-shim.js"' not in texto:
            problemas.append("index.html ya no carga claude-shim.js")
        salida[destino] = texto
        sha = subprocess.run(["git", "-C", str(origen), "rev-parse", "HEAD:" + fuente],
                             capture_output=True, text=True, check=True).stdout.strip()
        shas.append("%s %s" % (fuente, sha))
    if problemas:
        sys.exit("No se copio nada. Mariano cambio algo que hay que ajustar en tools/copiar-mariano.py:\n  "
                 + "\n  ".join(problemas))
    for destino, texto in salida.items():
        ruta = RAIZ / destino
        antes = ruta.read_text(encoding="utf-8").replace("\r\n", "\n") if ruta.exists() else None
        if antes != texto:
            ruta.write_text(texto, encoding="utf-8", newline="\n")
            print("actualizado:", destino)
    (RAIZ / "disponibilidad" / "origen.txt").write_text("\n".join(sorted(shas)) + "\n", encoding="utf-8", newline="\n")
    print("origen:", "; ".join(sorted(shas)))


if __name__ == "__main__":
    main()
