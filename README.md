# El Manantial · Cuaderno de ganado bovino

Aplicación web para llevar el registro de ganado bovino: animales (con fecha de nacimiento e ingreso a la finca), pesajes (con foto opcional y galería de evolución), plan de saneamiento por pesaje (vacunación, saca de nuches y baño para moscas/tábanos) y vacunaciones con fecha, ficha individual con curva de peso y ganancia diaria, recordatorios de próximas dosis, búsqueda, filtros, **inventario de insumos** (compras con factura, presentaciones, stock, consumo y costo promedio ponderado) y exportación a CSV/JSON.

- **Interfaz:** español, responsive, sin dependencias de CDN (Chart.js incluido en `public/js/`).
- **Fotos de pesajes y facturas:** opcionales, una por pesaje o compra. El navegador las redimensiona (lado mayor máx. 1280 px), elimina metadatos y las comprime a JPEG con calidad adaptativa hasta dejar cada archivo en ~250 KB o menos (si hiciera falta, reduce más el tamaño); el límite de seguridad del servidor es 3 MB. En producción se guardan en **Vercel Blob**; en la base solo se guarda su URL. En local se guardan en `instance/uploads/` y se sirven en `/medios/…`.
- **Multiusuario sin inicio de sesión:** cada pesaje y vacunación guarda el nombre de **operador** elegido en el navegador (se almacena en `localStorage`). Por defecto: `Sin identificar`.
- **Backend:** Flask 3 + plantillas Jinja + CSS propio.
- **Datos:** Turso (LibSQL) en producción; SQLite local en desarrollo y pruebas.

## Ejecutar en local

Requisitos: Python 3.10 o superior (probado con 3.12+).

```bash
cd ganaderia
python -m pip install -r requirements.txt
python app.py
```

Abre <http://127.0.0.1:5000>. La base local se crea sola en `instance/ganaderia.db` y las fotos en `instance/uploads/`.

Variables opcionales en local:

| Variable | Uso |
| --- | --- |
| `PORT` | Puerto del servidor local (por defecto `5000`). |
| `HOST` | Interfaz de escucha local (por defecto `127.0.0.1`; usa `0.0.0.0` para probar desde otro dispositivo de tu red). |
| `FLASK_DEBUG` | `1` activa el modo depuración con recarga automática (solo desarrollo local). |
| `DATABASE_PATH` | Ruta alternativa del archivo SQLite local. |
| `UPLOADS_PATH` | Carpeta alternativa para fotos en local (por defecto `instance/uploads/`). |
| `BLOB_READ_WRITE_TOKEN` | Si está definida, las fotos se suben a Vercel Blob también en local. |
| `TURSO_DATABASE_URL` + `TURSO_AUTH_TOKEN` | Si ambas están definidas, la app usa Turso también en local. |

## Despliegue gratuito: Vercel + Turso

> Vercel Hobby es gratuito solo para uso personal y no comercial. Turso Free no pide tarjeta.

### 1. Crear la base de datos en Turso

```bash
# Instala la CLI de Turso: https://docs.turso.tech/cli
turso auth signup          # o: turso auth login
turso db create ganaderia
turso db show ganaderia --url
turso db tokens create ganaderia
```

Guarda la URL (`libsql://…`) y el token. Las tablas se crean automáticamente en el primer arranque; no hay que ejecutar migraciones a mano.

### 2. Configurar Vercel

1. Sube este proyecto a un repositorio de GitHub (`ganaderia/` como raíz del repo, con `app.py`, `requirements.txt` y `public/`).
2. En Vercel: **Add New → Project** e importa el repositorio. Framework: **Other** (detección automática de Flask, sin build).
3. En **Settings → Environment Variables** añade, para Production (y Preview si quieres):
   - `TURSO_DATABASE_URL` = `libsql://…`
   - `TURSO_AUTH_TOKEN` = token de Turso
   - `BLOB_READ_WRITE_TOKEN` = token del almacén de fotos
4. Para las fotos: en **Storage → Blob** crea un almacén (acceso público) y conéctalo al proyecto; Vercel añade `BLOB_READ_WRITE_TOKEN` automáticamente. También se puede crear desde la CLI: `vercel blob create-store fotos --access public --yes`.
5. Deploy. La app queda en `https://tu-proyecto.vercel.app`.

Notas:

- En Vercel las dos variables de Turso son **obligatorias**. Si falta alguna, la app responde `503` con una página que explica qué configurar; nunca intenta usar SQLite local en Vercel (el sistema de archivos es efímero).
- Si falta `BLOB_READ_WRITE_TOKEN` en Vercel, la app sigue funcionando pero rechaza las subidas de fotos con un aviso; el resto de la aplicación funciona igual.
- Al arrancar en bases existentes se agregan solas las columnas `photo_url` (`weights`) y `entry_date` (`animals`), además de las tablas `weight_sanitation`, `products`, `supplies`, `supply_presentations`, `purchases`, `purchase_items` y `supply_movements` (migraciones idempotentes). En una base nueva el catálogo de productos se crea con **Delcinfox**, **Imidocarb-LH** y **Oxitetraciclina** y sus fórmulas iniciales; los alias antiguos quedan sin uso.
- Los archivos estáticos se sirven desde `public/` (Vercel los publica en su CDN y Flask los usa también en local).
- `GET /salud` devuelve `{"status": "ok", "database": "…"}` si la base responde, o `503` si hay un problema de configuración o conexión.
- Para redespliegues: `vercel --prod` o push a la rama conectada.

## Uso

- **Panel (`/`)**: animales activos, totales de pesajes y vacunaciones, alertas de vacunas (vencidas, vencen hoy o en ≤ 30 días), **aviso de insumos con stock bajo o agotado**, actividad reciente y **Peso del hato**: kilos actuales, peso inicial, ganancia total, promedio y ganancia por animal, calculados con el primer y el último pesaje de cada animal activo.
- **Animales (`/animales`)**: listado ordenado por el número de arete (orden natural: 1, 2, 10… y A-2 antes que A-10), filtros por estado (Activos, Vendidos, Fallecidos, Todos) y búsqueda instantánea por arete, nombre, raza o lote mientras se escribe; ignora mayúsculas y tildes, tolera letras omitidas y ordena primero las coincidencias más parecidas. En pantallas táctiles/estrechas cada animal se muestra como tarjeta con su último peso, su **ganancia** (total desde el primer pesaje, kg/día y días transcurridos hasta el último pesaje) y botón **Pesar**; en escritorio la tabla incluye la columna **Ganancia** y la de acciones con **Pesar** y ver ficha. Las alertas de próxima dosis quedan en el panel principal.
- **Pesar (`/animales/<id>/pesar`)**: flujo rápido pensado para el teléfono. El peso (kg) es el campo principal con teclado decimal; la fecha aparece como chip «Hoy» editable y el operador se autocarga desde el navegador con enlace «Cambiar»; la foto es opcional con botones grandes Cámara/Galería y la nota queda plegada en «Agregar nota». El botón **Guardar pesaje** queda fijo abajo, muestra «Guardando…» para evitar envíos dobles y, al terminar, enseña una tarjeta de éxito con **«¿Cuál pesamos ahora?»**: solo lista los animales activos que aún no tienen pesaje en esa fecha, con buscador por arete o nombre si hay varios; al tocar uno se abre directo su pesaje rápido y el animal recién pesado no aparece. Si ya están todos pesados muestra «Todos los animales están pesados para esta fecha.». También incluye **Volver a la lista** y enlaces para ver ficha o corregir el pesaje. Si hay un error (duplicado, peso o fecha inválidos, foto rechazada) se conservan el peso, la fecha, el operador, la nota y la foto elegida.
- **Fechas de nacimiento e ingreso**: se escriben como `dd/mm/aaaa` con teclado numérico y autoformato de `/` (también se acepta `d/m/aaaa` e ISO `aaaa-mm-dd` en el servidor). Junto al campo hay un botón de calendario nativo. Ambas fechas son opcionales, no pueden ser futuras y el ingreso no puede ser anterior al nacimiento; en un animal nuevo el ingreso inicia con la fecha de hoy. La ficha, el CSV y el respaldo las incluyen.
- **Plan de saneamiento (opcional)**: bloque plegable debajo del pesaje en **Pesar**, en la ficha y al editar el pesaje. Permite marcar **Vacunación**, **Saca de nuches** y **Baño para moscas/tábanos**, con el producto usado en cada actividad. En Vacunación se pueden agregar **varias vacunas en un mismo pesaje** (cada una con producto, dosis en ml, lote y «Próxima dosis» opcionales); cada vacuna crea un registro real en `vaccinations` ligado al pesaje (producto «Vacunación» si se deja vacío) y solo genera recordatorio si se llena la próxima dosis. Al editar o eliminar el pesaje se crean, actualizan o eliminan las vacunas ligadas; desmarcar Vacunación las elimina todas. El campo Producto ofrece sugerencias con las vacunas ya registradas y el catálogo activo (únicas, sin distinguir mayúsculas, tildes ni el genérico «Vacunación»), seleccionables o con texto libre; una vacuna nueva queda disponible como sugerencia en la ficha, el pesaje rápido, la edición de pesajes y la edición de vacunaciones. El resumen aparece en la ficha, el historial de pesajes, el CSV y el respaldo.
- **Productos y fórmulas (`/productos`)**: catálogo editable de productos con un solo campo **Nombre**, activar/desactivar, tipo de fórmula (**sin fórmula**, **proporcional al peso** o **opciones fijas en ml**), dosis/kilogramos, opciones fijas y redondeo (ml enteros por defecto, medio ml o un decimal). Al elegir un producto en pesaje rápido, saneamiento, ficha o edición de vacunación se muestran **chips de dosis sugerida** que llenan el campo Dosis (ml), siempre editable: Delcinfox calcula `1 ml por cada 40 kg`, Imidocarb-LH `2,5 ml por cada 100 kg` y Oxitetraciclina ofrece `15 ml` y `20 ml`. En formularios proporcionales se usa el peso escrito en el formulario; en ficha y edición de vacunación se usa el último peso disponible (si no hay peso, no se calcula dosis proporcional). Los nombres se reconocen sin distinguir mayúsculas; si el texto no coincide con un producto se guarda tal cual. Renombrar un producto actualiza sus registros existentes.
- **Insumos (`/insumos`)**: inventario independiente del catálogo de productos, con vínculo opcional 1 a 1 con un producto. Categorías: **Medicina** (medicamentos, vacunas y suplementos), **Alimento**, **Materiales**, **Herramientas** y **Otro**. Unidades base: `kg`, `g`, `L`, `ml`, `unidad` y `dosis`. Cada insumo tiene stock mínimo (avisa en el panel y listado si el stock está bajo o agotado), presentaciones (p. ej. bulto 50 kg = 50 kg; frasco 100 ml = 100 ml), stock actual, costo promedio ponderado, valor del stock y consumo por rango de fechas. El stock es la suma de movimientos (stock inicial, entradas por compra, salidas y ajustes); las salidas manuales y los ajustes se registran desde la ficha. Una salida que supere el stock se rechaza salvo que se marque la casilla de confirmar stock negativo.
- **Compras (`/insumos/compras`)**: factura con fecha (puede ser de ayer), proveedor, número opcional, total, notas y foto opcional (mismo compresor y almacenamiento que los pesajes). Varias líneas por compra con insumo, presentación y cantidad (convertida a unidad base), costo unitario y subtotal; se pueden crear insumos nuevos al vuelo. Si el total escrito no coincide con la suma de líneas se avisa y no se guarda. Editar o eliminar una compra revierte y recalcula stock y costo promedio; si algún insumo quedaría con stock negativo, la operación se bloquea con aviso.
- **Consumo automático por vacunaciones**: al vincular un insumo de Medicina (unidad `ml` o `L`) con un producto, cada vacunación de ese producto con dosis numérica en ml (`5`, `5 ml`, `2,5 ml`, `10 cc`) genera una salida automática; al editar la dosis/fecha o eliminar la vacunación, la salida se actualiza o elimina. Saneamiento y otros consumos son salidas manuales. Al crear un insumo vinculado con vacunaciones previas se informa el consumo histórico y se exige un stock inicial anterior o igual a la primera vacunación y suficiente para cubrirlo; esas vacunaciones quedan como salidas históricas y el costo histórico usa el costo unitario inicial indicado.
- **Ficha del animal (`/animales/<id>`)**: datos, nacimiento, edad, ingreso a la finca, curva de peso, ganancia total y diaria, historial de pesajes (con diferencia respecto al anterior, miniatura de la foto y resumen de saneamiento), galería de evolución con las fotos ordenadas por fecha, visor ampliado, vacunaciones con próxima dosis, y formularios para añadir pesajes y vacunas. En móvil incluye el botón **Registrar pesaje** arriba y una barra inferior fija que abre el flujo rápido; el formulario de pesaje embebido aparece antes de la curva, la galería y la tabla.
- **Fotos**: al registrar o editar un pesaje se puede tomar una foto con la cámara trasera o elegirla de la galería; es opcional. Con JavaScript los botones Cámara/Galería reemplazan al selector nativo; sin JavaScript se muestra el selector de archivo estándar. Al editarla se puede reemplazar o quitar. Al eliminar un pesaje se borra también su imagen.
- **Reglas**: un pesaje por animal y día (editable); arete único en mayúsculas entre animales activos; una vacunación solo genera recordatorio si es la más reciente de ese producto (sin distinguir mayúsculas) y tiene próxima fecha; cada próxima dosis del saneamiento se valida individualmente y no puede ser anterior al pesaje. Si se edita o elimina cualquiera de las vacunaciones creadas desde el saneamiento, el bloque de saneamiento se mantiene sincronizado.
- **Texto grande del teléfono**: la interfaz de pesaje, ficha, edición, listado y mensajes está preparada para la escala de fuente del sistema (probada a 360/390 px con fuente al 150–200 %): los controles crecen, las etiquetas y chips se envuelven sin superponerse y las barras fijas no tapan el contenido.
- **Eliminar**: los animales se borran de forma lógica (desaparecen del listado y su arete se puede reutilizar); sus registros siguen en el respaldo JSON. Pesajes y vacunaciones se eliminan definitivamente.
- **Datos (`/datos`)**: descarga de `animales.csv` (incluye `Fecha de ingreso`), `pesajes.csv` (incluye columnas de saneamiento y `Foto (URL)`), `vacunaciones.csv` (UTF-8 con BOM, separador `;`, decimales con coma) y `respaldo.json` (copia completa; cada pesaje y compra incluye `photo_url`, y el respaldo añade `saneamiento`, `insumos`, `insumos_presentaciones`, `compras`, `compras_lineas` e `insumos_movimientos`).
- **Operador**: botón «Operador» en la barra superior para cambiar el nombre guardado en ese navegador. Los formularios de pesaje y vacunación lo rellenan automáticamente.

### Endpoints útiles

| Ruta | Descripción |
| --- | --- |
| `GET /salud` | Comprobación de estado (JSON). |
| `GET /animales/<id>/pesar` | Formulario de pesaje rápido (y tarjeta de éxito tras guardar). |
| `POST /animales/<id>/pesar` | Guarda un pesaje nuevo desde el flujo rápido. |
| `GET /exportar/animales.csv` | Animales activos y último peso. |
| `GET /exportar/pesajes.csv` | Todos los pesajes. |
| `GET /exportar/vacunaciones.csv` | Todas las vacunaciones. |
| `GET /exportar/respaldo.json` | Respaldo completo (incluye animales archivados). |
| `GET /productos` | Catálogo editable de productos y fórmulas. |
| `POST /productos/nuevo` | Agrega un producto al catálogo. |
| `POST /productos/<id>/editar` | Edita nombre, fórmula y estado de un producto. |
| `POST /productos/<id>/estado` | Activa o desactiva un producto. |
| `GET /insumos` | Listado de insumos con stock, costo y filtros. |
| `POST /insumos/nuevo` | Crea un insumo con su stock inicial. |
| `GET /insumos/<id>` | Ficha, movimientos, presentaciones y consumo. |
| `GET /insumos/compras` | Listado de compras. |
| `POST /insumos/compras/nueva` | Registra una compra con sus líneas y foto. |
| `GET /medios/pesajes/…` | Fotos locales de pesajes (solo desarrollo). |
| `GET /medios/compras/…` | Fotos locales de facturas (solo desarrollo). |

## Copias de seguridad

- Descarga el **respaldo JSON** desde `/datos` al terminar jornadas importantes y guárdalo fuera del servidor.
- Turso guarda copias y permite volcados con su CLI (`turso db shell ganaderia`); consulta la documentación de Turso para retención y recuperación.
- El respaldo JSON y el CSV guardan la **URL** de cada foto, no el archivo. Las imágenes viven en Vercel Blob (plan Hobby: 1 GB, ~2.000 subidas y 10 GB de tráfico al mes incluidos); si necesitas conservarlas fuera de la app, descarga las que te interesen desde su enlace.
- La aplicación no incluye importación de respaldos: el JSON sirve para conservar la información y migrarla con herramientas propias o la CLI de Turso.

## Seguridad y limitaciones

- **No hay inicio de sesión:** cualquiera que tenga el enlace puede ver, crear, editar y eliminar registros. Compártelo solo con tu equipo de confianza. El nombre de operador es una etiqueta de trazabilidad, no una credencial.
- Las respuestas llevan `Cache-Control: no-store`, cabeceras `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` y una política CSP que solo permite recursos propios y, para imágenes, `data:`, `blob:` y el dominio público de Vercel Blob (sin scripts en línea). La cámara solo se usa mediante el selector nativo del navegador (`input type="file"`); la app no accede a la cámara ni al micrófono por su cuenta.
- Las fotos se validan por su firma binaria real (JPG, PNG o WebP), no por la extensión, y tienen un máximo de 3 MB (4 MB por petición completa). La compresión fuerte ocurre en el navegador antes de enviar; el servidor no vuelve a comprimir.
- Con ~250 KB por foto, el 1 GB gratuito de Vercel Blob alcanza para unas 4.000 imágenes (además de ~2.000 subidas al mes del plan Hobby).
- No hay límite de intentos ni papelera de recuperación: las eliminaciones de pesajes/vacunas/insumos sin movimientos son definitivas; las compras y movimientos manuales se pueden eliminar revirtiendo stock.
- Validaciones en servidor y cliente; los formularios usan `POST` y redirección con avisos por query string (`?ok=`/`?error=`) sin cookies de sesión.

## Pruebas

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

Las pruebas usan SQLite temporal y no necesitan Turso. El camino remoto de Turso (`turso_serverless`) no está cubierto por pruebas automáticas en este entorno.

## Estructura

```
ganaderia/
├── app.py              # Punto de entrada: exporta `app` (Vercel) y ejecuta en local
├── web.py              # Fábrica de Flask, rutas, validación de peticiones, exportaciones
├── db.py               # Adaptador SQLite/Turso, esquema, migración y consultas
├── storage.py          # Fotos: Vercel Blob (REST) en producción, archivos locales en desarrollo
├── domain.py           # Reglas de negocio, métricas, recordatorios y filtros Jinja
├── templates/          # Vistas Jinja
├── public/             # CSS, JS, Chart.js y favicon (servidos como estáticos)
├── tests/              # Pruebas con pytest
├── requirements.txt
├── requirements-dev.txt
└── .env.example
```
