# Avisos de software de terceros — Sistema Tienda MiniSuper v1.0.6

- **Producto:** Sistema Tienda MiniSuper v1.0.6.
- **Fecha del inventario:** 2026-12-29.
- **Ámbito:** bundle web (frontend, contenido servido desde `frontend/dist/`) y bundle de escritorio, en lo que respecta a las dependencias declaradas en el bloqueo de dependencias del frontend.
- **Fuente del inventario:** `frontend/package-lock.json`. Los recuentos, identificadores SPDX y paquetes citados se obtuvieron de dicho archivo.

El presente aviso acompaña al producto para dar cumplimiento a las obligaciones de atribución de las licencias de software de terceros.

## 1. Componentes propios

Los siguientes elementos son creaciones originales del negocio **Mini Super Doña Delfi y Don Martín**, titular exclusivo de todos los derechos sobre ellos:

| Elemento | Ubicación | Descripción | Régimen de derechos |
| --- | --- | --- | --- |
| Icono de escritorio | `desktop/tienda.ico` | Identificador neutro del programa para Windows. | Todos los derechos reservados. |
| Lógica de la tienda y adaptador de impresión | `backend/`, `desktop/qt/` | Código propio del titular. Las dependencias conservan sus respectivas licencias. | Todos los derechos reservados. |

**No se concede licencia de reproducción, distribución, modificación ni uso sobre los logotipos `2.png`, `icono.svg` y `favicon.svg`.** Estos archivos de versiones anteriores ya no forman parte de la distribución. Cada tienda puede elegir sus propios logotipos. El código propio de la tienda no está sujeto a obligaciones de atribución de terceros.

## 2. Resumen de licencias del lockfile

Recuento de entradas de `frontend/package-lock.json` según el campo `license`:

| Licencia (identificador SPDX) | Entradas |
| --- | ---: |
| MIT | 191 |
| ISC | 17 |
| MPL-2.0 | 12 |
| Apache-2.0 | 3 |
| BSD-3-Clause | 3 |
| 0BSD | 1 |
| CC-BY-4.0 | 1 |
| BlueOak-1.0.0 | 1 |
| MIT AND ISC | 1 |
| **Total con licencia declarada** | **230** |

- **Raíz del lockfile (`packages[""]`):** con el identificador `UNLICENSED` para el paquete propio del proyecto, no de una dependencia de terceros (véase el apartado 1).
- **GPL / AGPL / LGPL (cualquier versión):** 0 entradas en el lockfile. La situación de PyQt5 se documenta por separado en el apartado 4.

## 3. Avisos por licencia, atribución y URLs oficiales

Los textos íntegros de cada licencia se encuentran en `frontend/node_modules/<paquete>/LICENSE` (o `LICENSE.md`, según el paquete) y en las URLs oficiales indicadas. La atribución se reproduce a continuación para las licencias que la exigen.

### MPL-2.0 — Mozilla Public License 2.0 (12 entradas)

- **lightningcss** y sus 11 binarios nativos opcionales: `lightningcss-android-arm64`, `lightningcss-darwin-arm64`, `lightningcss-darwin-x64`, `lightningcss-freebsd-x64`, `lightningcss-linux-arm-gnueabihf`, `lightningcss-linux-arm64-gnu`, `lightningcss-linux-arm64-musl`, `lightningcss-linux-x64-gnu`, `lightningcss-linux-x64-musl`, `lightningcss-win32-arm64-msvc`, `lightningcss-win32-x64-msvc`.
- **Uso:** herramienta de build (procesado y minificación de CSS en la cadena Vite/Tailwind). **No ha sido modificada**; se distribuye tal cual y su código fuente está disponible públicamente.
- **URL oficial de la licencia:** <https://www.mozilla.org/en-US/MPL/2.0/>
- **Proyecto:** <https://github.com/parcel-bundler/lightningcss>

### CC-BY-4.0 — Creative Commons Attribution 4.0 International (1 entrada)

- **caniuse-lite** — «© caniuse.com contributors». Se requiere atribución al titular; la licencia permite uso y redistribución, incluso comercial, con reconocimiento de autoría e indicación de cambios, si los hubiera.
- **URL oficial de la licencia:** <https://creativecommons.org/licenses/by/4.0/>
- **Proyecto:** <https://github.com/browserslist/caniuse-lite>

### MIT (191 entradas)

Licencia permisiva; requiere conservar el aviso de copyright y el texto de la licencia. Atribuciones relevantes:

- **react** y **react-dom** — © Meta Platforms, Inc. y afiliados. <https://github.com/facebook/react> · <https://react.dev/>
- **recharts** — © Recharts contributors. <https://github.com/recharts/recharts>
- **axios** — © 2014-present Matt Zabriskie & Collaborators. <https://github.com/axios/axios>
- **react-router** y **react-router-dom** — © React Training LLC 2015-2019, Remix Software Inc. 2020-2021, Shopify Inc. 2022-2023. <https://github.com/remix-run/react-router>
- **cookie** — © 2012-2014 Roman Shtylman, © 2015 Douglas Christopher Wilson. <https://github.com/jshttp/cookie>
- **set-cookie-parser** — © 2015 Nathan Friedly. <https://github.com/nfriedly/set-cookie-parser>
- El resto de paquetes MIT conservan su aviso en `frontend/node_modules/<paquete>/LICENSE`.
- **URL oficial de la licencia:** <https://opensource.org/license/mit>

```text
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### Apache-2.0 (3 entradas)

- Paquetes: `baseline-browser-mapping`, `detect-libc` y `typescript`.
- **URL oficial de la licencia:** <https://www.apache.org/licenses/LICENSE-2.0/>

### ISC (17 entradas)

- Paquetes representativos: `d3-array`, `d3-color`, `d3-format`, `d3-interpolate`, `d3-path`, `d3-scale`, `d3-shape`, `d3-time`, `d3-time-format`, `d3-timer`, `electron-to-chromium` y `lru-cache`, entre otros. Cada paquete conserva su propio aviso de copyright.
- **URL oficial de la licencia:** <https://opensource.org/license/isc>

### BSD-3-Clause (3 entradas)

- Paquetes: `d3-ease`, `react-transition-group`, `source-map-js`.
- **URL oficial de la licencia:** <https://opensource.org/license/bsd-3-clause>

### 0BSD (1 entrada)

- Paquete: `tslib` (copia anidada bajo `@tailwindcss/oxide-wasm32-wasi`). Licencia de dominio público equivalente, sin obligación de atribución.
- **URL oficial de la licencia:** <https://opensource.org/license/0bsd>

### BlueOak-1.0.0 (1 entrada)

- Paquete: `graceful-fs`. Licencia permisiva con cláusula de no promoción.
- **URL oficial de la licencia:** <https://blueoakcouncil.org/license/1.0.0>

### MIT AND ISC (1 entrada)

- Paquete: `victory-vendor`. Doble licencia: resultan aplicables tanto el texto MIT como el ISC; consúltense ambos en `frontend/node_modules/victory-vendor/LICENSE`.

## 4. Aviso específico sobre PyQt5

PyQt5 no figura en `frontend/package-lock.json` (pertenece al entorno Python del componente de escritorio), pero se documenta por formar parte de la cadena tecnológica del producto.

- **Titular:** Riverbank Computing Limited.
- **Régimen:** doble licencia **GPLv3 o licencia comercial**, a elección del distribuidor.
- **Consecuencias para la distribución comercial:** es necesario adquirir una licencia comercial de Riverbank **o** cumplir íntegramente con GPLv3, incluidas sus obligaciones de disponibilidad de código fuente y de licenciamiento de la aplicación distribuida.
- **Estado:** decisión pendiente del titular del negocio **Mini Super Doña Delfi y Don Martín**. Hasta que se resuelva, no se otorga ninguna representación en sentido contrario.
- **URL oficial:** <https://www.riverbankcomputing.com/software/pyqt/license>

### Lectura de comprobantes XML

El servidor incorpora [defusedxml](https://github.com/tiran/defusedxml), de Christian Heimes, bajo la licencia PSF 2.

```text
PYTHON SOFTWARE FOUNDATION LICENSE VERSION 2
--------------------------------------------

1. This LICENSE AGREEMENT is between the Python Software Foundation
("PSF"), and the Individual or Organization ("Licensee") accessing and
otherwise using this software ("Python") in source or binary form and
its associated documentation.

2. Subject to the terms and conditions of this License Agreement, PSF
hereby grants Licensee a nonexclusive, royalty-free, world-wide
license to reproduce, analyze, test, perform and/or display publicly,
prepare derivative works, distribute, and otherwise use Python
alone or in any derivative version, provided, however, that PSF's
License Agreement and PSF's notice of copyright, i.e., "Copyright (c)
2001, 2002, 2003, 2004, 2005, 2006, 2007, 2008 Python Software Foundation;
All Rights Reserved" are retained in Python alone or in any derivative
version prepared by Licensee.

3. In the event Licensee prepares a derivative work that is based on
or incorporates Python or any part thereof, and wants to make
the derivative work available to others as provided herein, then
Licensee hereby agrees to include in any such work a brief summary of
the changes made to Python.

4. PSF is making Python available to Licensee on an "AS IS"
basis.  PSF MAKES NO REPRESENTATIONS OR WARRANTIES, EXPRESS OR
IMPLIED.  BY WAY OF EXAMPLE, BUT NOT LIMITATION, PSF MAKES NO AND
DISCLAIMS ANY REPRESENTATION OR WARRANTY OF MERCHANTABILITY OR FITNESS
FOR ANY PARTICULAR PURPOSE OR THAT THE USE OF PYTHON WILL NOT
INFRINGE ANY THIRD PARTY RIGHTS.

5. PSF SHALL NOT BE LIABLE TO LICENSEE OR ANY OTHER USERS OF PYTHON
FOR ANY INCIDENTAL, SPECIAL, OR CONSEQUENTIAL DAMAGES OR LOSS AS
A RESULT OF MODIFYING, DISTRIBUTING, OR OTHERWISE USING PYTHON,
OR ANY DERIVATIVE THEREOF, EVEN IF ADVISED OF THE POSSIBILITY THEREOF.

6. This License Agreement will automatically terminate upon a material
breach of its terms and conditions.

7. Nothing in this License Agreement shall be deemed to create any
relationship of agency, partnership, or joint venture between PSF and
Licensee.  This License Agreement does not grant permission to use PSF
trademarks or trade name in a trademark sense to endorse or promote
products or services of Licensee, or any third party.

8. By copying, installing or otherwise using Python, Licensee
agrees to be bound by the terms and conditions of this License
Agreement.
```

## 5. Deuda documentada

- **Recharts 2.x:** versión *deprecated* (licencia MIT; **no bloquea** la distribución). Migrar a la versión 3 en un *sprint* dedicado, con prueba de **regresión visual** de las gráficas antes de aceptar el cambio.

## 6. Mantenimiento

Este documento debe actualizarse **cada vez que cambie `frontend/package-lock.json`**: revisar el recuento de licencias, incorporar paquetes nuevos y comprobar que las atribuciones y URLs sigan siendo válidas.

Al ejecutar `npm run build` en `frontend/`, el script `postbuild` copia este archivo a `frontend/dist/THIRD_PARTY_NOTICES.md`. Solo hay que mantener el original en la raíz del repositorio.
