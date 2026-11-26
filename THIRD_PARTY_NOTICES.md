# Avisos de software de terceros — Mini Super v0.1.0

- **Producto:** Mini Super v0.1.0.
- **Fecha del inventario:** 2026-11-23.
- **Ámbito:** bundle web (frontend, contenido servido desde `frontend/dist/`) y bundle de escritorio, en lo que respecta a las dependencias declaradas en el bloqueo de dependencias del frontend.
- **Fuente del inventario:** `frontend/package-lock.json`. Los recuentos, identificadores SPDX y paquetes citados se obtuvieron de dicho archivo, que no ha sido regenerado ni modificado para elaborar este documento.

El presente aviso acompaña al producto para dar cumplimiento a las obligaciones de atribución de las licencias de software de terceros.

## 1. Componentes propios

Los siguientes elementos son creaciones originales del negocio **Mini Super Doña Delfi y Don Martín**, titular exclusivo de todos los derechos sobre ellos:

| Elemento | Ubicación | Descripción | Régimen de derechos |
| --- | --- | --- | --- |
| `2.png` | `frontend/public/2.png` | Logotipo principal. Es un archivo JPEG real (cabecera `FF D8 FF E0`) de 65.483 bytes, pese a la extensión `.png`. | Todos los derechos reservados. |
| `icono.svg` | `frontend/public/icono.svg` | Icono vectorial del negocio. | Todos los derechos reservados. |
| `favicon.svg` | `frontend/public/favicon.svg` | Favicon vectorial del negocio. | Todos los derechos reservados. |
| `poe_final_2.2.py` | `./poe_final_2.2.py` | Código propio del titular, sin licencia de terceros asociada. | Todos los derechos reservados. |

**No se concede licencia de reproducción, distribución, modificación ni uso sobre los logotipos `2.png`, `icono.svg` y `favicon.svg`.** Su empleo queda limitado a la identidad visual del producto Mini Super. `poe_final_2.2.py` se menciona únicamente para dejar constancia de su autoría; no está sujeto a obligaciones de atribución de terceros.

## 2. Resumen de licencias del lockfile

Recuento de entradas de `frontend/package-lock.json` según el campo `license`:

| Licencia (identificador SPDX) | Entradas |
| --- | ---: |
| MIT | 276 |
| ISC | 20 |
| MPL-2.0 | 12 |
| Apache-2.0 | 9 |
| BSD-3-Clause | 4 |
| BSD-2-Clause | 2 |
| MIT-0 | 1 |
| 0BSD | 1 |
| CC-BY-4.0 | 1 |
| BlueOak-1.0.0 | 1 |
| MIT AND ISC | 1 |
| **Total con licencia declarada** | **328** |

- **Raíz del lockfile (`packages[""]`):** sin licencia declarada; se trata del paquete propio del proyecto, no de una dependencia de terceros (véase el apartado 1).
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

### MIT (276 entradas)

Licencia permisiva; requiere conservar el aviso de copyright y el texto de la licencia. Atribuciones relevantes:

- **react** y **react-dom** — © Meta Platforms, Inc. y afiliados. <https://github.com/facebook/react> · <https://react.dev/>
- **recharts** — © Recharts contributors. <https://github.com/recharts/recharts>
- **axios** — © Natalio Pessano. <https://github.com/axios/axios>
- El resto de paquetes MIT conservan su aviso en `frontend/node_modules/<paquete>/LICENSE`.
- **URL oficial de la licencia:** <https://opensource.org/license/mit>

### Apache-2.0 (9 entradas)

- **@playwright/test** — © Microsoft Corporation. <https://github.com/microsoft/playwright>
- **URL oficial de la licencia:** <https://www.apache.org/licenses/LICENSE-2.0/>

### ISC (20 entradas)

- Paquetes representativos: `d3-array`, `d3-color`, `d3-format`, `d3-interpolate`, `d3-path`, `d3-scale`, `d3-shape`, `d3-time`, `d3-time-format`, `d3-timer`, `electron-to-chromium` y copias anidadas de `lru-cache`, entre otros. Cada paquete conserva su propio aviso de copyright.
- **URL oficial de la licencia:** <https://opensource.org/license/isc>

### BSD-3-Clause (4 entradas)

- Paquetes: `d3-ease`, `react-transition-group`, `source-map-js`, `tough-cookie`.
- **URL oficial de la licencia:** <https://opensource.org/license/bsd-3-clause>

### BSD-2-Clause (2 entradas)

- Paquetes: `entities`, `webidl-conversions`.
- **URL oficial de la licencia:** <https://opensource.org/license/bsd-2-clause>

### MIT-0 (1 entrada)

- Paquete: `@csstools/color-helpers`. Licencia MIT sin obligación de atribución, aunque se conserva el aviso original.
- **URL oficial de la licencia:** <https://opensource.org/license/mit-0>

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

## 5. Deuda documentada

- **Recharts 2.x:** versión *deprecated* (licencia MIT; **no bloquea** la distribución). Migrar a la versión 3 en un *sprint* dedicado, con prueba de **regresión visual** de las gráficas antes de aceptar el cambio.
- **whatwg-encoding:** dependencia transitiva marcada como *deprecated*. Mantener bajo seguimiento y actualizar cuando la cadena de dependencias ofrezca una alternativa soportada, evitando cambios directos en el lockfile fuera de un ciclo de actualización controlado.

## 6. Mantenimiento

Este documento debe actualizarse **cada vez que cambie `frontend/package-lock.json`**: revisar el recuento de licencias, incorporar paquetes nuevos y comprobar que las atribuciones y URLs sigan siendo válidas.

Existe una copia idéntica en `frontend/public/THIRD_PARTY_NOTICES.md`. Vite copia el contenido de `frontend/public/` en `frontend/dist/`, por lo que no es necesario modificar `vite.config.ts`. El script `prebuild` de `frontend/package.json` sincroniza automáticamente la copia desde este archivo raíz antes de cada construcción.
