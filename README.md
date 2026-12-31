# El Manantial · Cuaderno de ganado bovino

Aplicación web para llevar el registro de ganado bovino: animales (con fecha de nacimiento e ingreso a la finca), pesajes (con foto opcional y galería de evolución), plan de saneamiento por pesaje (vacunación, saca de nuches y baño para moscas/tábanos) y vacunaciones con fecha, ficha individual con curva de peso y ganancia diaria, recordatorios de próximas dosis, búsqueda, filtros, **inventario de insumos** (compras con factura, presentaciones, stock, consumo y costo promedio ponderado) y exportación a CSV/JSON.

- **Interfaz:** español, responsive, sin dependencias de CDN (Chart.js incluido en `public/js/`).
- **Fotos de pesajes y facturas:** opcionales, una por pesaje o compra. El navegador las redimensiona (lado mayor máx. 1280 px), elimina metadatos y las comprime a JPEG con calidad adaptativa hasta dejar cada archivo en ~250 KB o menos (si hiciera falta, reduce más el tamaño); el límite de seguridad del servidor es 3 MB. En producción se guardan en **Vercel Blob**; en la base solo se guarda su URL. En local se guardan en `instance/uploads/` y se sirven en `/medios/…`.
- **Acceso:** la consulta y las descargas quedan abiertas. Una contraseña compartida habilita crear, editar y borrar datos; cada pesaje y vacunación sigue guardando el nombre de **operador** elegido en el navegador.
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
| `APP_EDIT_PASSWORD` | Contraseña compartida necesaria para guardar cambios. |
| `FLASK_SECRET_KEY` | Clave opcional para firmar sesiones; si no se define, se usa `APP_EDIT_PASSWORD`. |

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
   - `APP_EDIT_PASSWORD` = contraseña compartida, larga y difícil de adivinar
   - `FLASK_SECRET_KEY` = clave aleatoria de sesión (recomendado; puede dejarse sin definir)
4. Para las fotos: en **Storage → Blob** crea un almacén (acceso público) y conéctalo al proyecto; Vercel añade `BLOB_READ_WRITE_TOKEN` automáticamente. También se puede crear desde la CLI: `vercel blob create-store fotos --access public --yes`.
5. Deploy. La app queda en `https://tu-proyecto.vercel.app`.

Notas:

- En Vercel las dos variables de Turso son **obligatorias**. Si falta alguna, la app responde `503` con una página que explica qué configurar; nunca intenta usar SQLite local en Vercel (el sistema de archivos es efímero).
- Si falta `BLOB_READ_WRITE_TOKEN` en Vercel, la app sigue funcionando pero rechaza las subidas de fotos con un aviso; el resto de la aplicación funciona igual.
- Si falta `APP_EDIT_PASSWORD`, la app permite consultar y descargar, pero bloquea las operaciones de escritura.
- Al arrancar en bases existentes se agregan solas las columnas faltantes. La migración de dosis copia una vez las fórmulas de productos vinculados a sus insumos y no recalcula movimientos ni stock; conserva las tablas heredadas para no reconstruir tablas con referencias. En una base nueva no se crea un catálogo de productos aparte ni se precargan medicamentos.
- Los archivos estáticos se sirven desde `public/` (Vercel los publica en su CDN y Flask los usa también en local).
- `GET /salud` devuelve `{"status": "ok", "database": "…"}` si la base responde, o `503` si hay un problema de configuración o conexión.
- Para redespliegues: `vercel --prod` o push a la rama conectada.

## Uso

- **Panel (`/`)**: animales activos, totales de pesajes y vacunaciones, alertas de vacunas (vencidas, vencen hoy o en ≤ 30 días), **aviso de insumos con stock bajo o agotado**, actividad reciente y **Peso del hato**: kilos actuales, peso inicial, ganancia total, promedio y ganancia por animal, calculados con el primer y el último pesaje de cada animal activo.
- **Animales (`/animales`)**: listado ordenado por el número de arete (orden natural: 1, 2, 10… y A-2 antes que A-10), filtros por estado (Activos, Vendidos, Fallecidos, Todos) y búsqueda instantánea por arete, nombre, raza o lote mientras se escribe; ignora mayúsculas y tildes, tolera letras omitidas y ordena primero las coincidencias más parecidas. En pantallas táctiles/estrechas cada animal se muestra como tarjeta con su último peso, su **ganancia** (total desde el primer pesaje, kg/día y días transcurridos hasta el último pesaje) y botón **Pesar**; en escritorio la tabla incluye la columna **Ganancia** y la de acciones con **Pesar** y ver ficha. Las alertas de próxima dosis quedan en el panel principal.
- **Pesar (`/animales/<id>/pesar`)**: flujo rápido pensado para el teléfono. El peso (kg) es el campo principal con teclado decimal; la fecha aparece como chip «Hoy» editable y el operador se autocarga desde el navegador con enlace «Cambiar»; la foto es opcional con botones grandes Cámara/Galería y la nota queda plegada en «Agregar nota». El botón **Guardar pesaje** queda fijo abajo, muestra «Guardando…» para evitar envíos dobles y, al terminar, enseña una tarjeta de éxito con **«¿Cuál pesamos ahora?»**: solo lista los animales activos que aún no tienen pesaje en esa fecha, con buscador por arete o nombre si hay varios; al tocar uno se abre directo su pesaje rápido y el animal recién pesado no aparece. Si ya están todos pesados muestra «Todos los animales están pesados para esta fecha.». También incluye **Volver a la lista** y enlaces para ver ficha o corregir el pesaje. Si hay un error (duplicado, peso o fecha inválidos, foto rechazada) se conservan el peso, la fecha, el operador, la nota y la foto elegida.
- **Fechas de nacimiento e ingreso**: se escriben como `dd/mm/aaaa` con teclado numérico y autoformato de `/` (también se acepta `d/m/aaaa` e ISO `aaaa-mm-dd` en el servidor). Junto al campo hay un botón de calendario nativo. Ambas fechas son opcionales, no pueden ser futuras y el ingreso no puede ser anterior al nacimiento; en un animal nuevo el ingreso inicia con la fecha de hoy. La ficha, el CSV y el respaldo las incluyen.
- **Plan de saneamiento (opcional)**: bloque plegable debajo del pesaje en **Pesar**, en la ficha y al editar el pesaje. Permite marcar **Vacunación**, **Saca de nuches** y **Baño para moscas/tábanos**, con el producto usado en cada actividad. En Vacunación se pueden agregar **varias vacunas en un mismo pesaje** (cada una con producto, dosis en ml, lote y «Próxima dosis» opcionales); cada vacuna crea un registro real en `vaccinations` ligado al pesaje (producto «Vacunación» si se deja vacío) y solo genera recordatorio si se llena la próxima dosis. El campo Producto ofrece sugerencias con nombres ya usados y con insumos de Medicina en ml/L que tienen fórmula; también acepta texto libre.
- **Dosis (`/dosis`)**: muestra en acordeón solo insumos con fórmula configurada. El botón **Agregar dosis** abre un modal para buscar un insumo existente de categoría Medicina y unidad ml o L que aún no tenga fórmula. La fórmula queda guardada en el propio insumo y se puede editar aquí o desde su ficha. Al elegir un insumo con fórmula en pesaje rápido, saneamiento o vacunaciones se muestran chips de dosis sugerida; el campo Dosis sigue editable.
- **Insumos (`/insumos`)**: inventario y fuente única de los medicamentos configurables. Categorías: **Medicina** (medicamentos, vacunas y suplementos), **Alimento**, **Materiales**, **Herramientas** y **Otro**. Unidades base: `kg`, `g`, `L`, `ml`, `unidad` y `dosis`. Cada insumo tiene stock mínimo, presentaciones, stock actual, costo promedio ponderado, valor del stock y consumo por rango de fechas. El stock es la suma de movimientos (stock inicial, entradas por compra, salidas y ajustes); las salidas manuales y los ajustes se registran desde la ficha. Una salida que supere el stock se rechaza salvo que se marque la casilla de confirmar stock negativo.
- **Compras (`/insumos/compras`)**: factura con fecha (puede ser de ayer), proveedor, número opcional, total, notas y foto opcional (mismo compresor y almacenamiento que los pesajes). Varias líneas por compra con insumo, presentación y cantidad (convertida a unidad base), costo unitario y subtotal; se pueden crear insumos nuevos al vuelo. Si el total escrito no coincide con la suma de líneas se avisa y no se guarda. Editar o eliminar una compra revierte y recalcula stock y costo promedio; si algún insumo quedaría con stock negativo, la operación se bloquea con aviso.
- **Consumo automático por vacunaciones**: cuando el nombre de la vacunación coincide con un insumo Medicina (unidad `ml` o `L`), cada dosis numérica en ml (`5`, `5 ml`, `2,5 ml`, `10 cc`) genera una salida automática. Al editar la dosis/fecha o eliminar la vacunación, la salida se actualiza o elimina. Al crear un insumo que coincide con vacunaciones previas se informa el consumo histórico y se exige un stock inicial suficiente con fecha anterior o igual a la primera vacunación.
- **Ficha del animal (`/animales/<id>`)**: datos, nacimiento, edad, ingreso a la finca, curva de peso, ganancia total y diaria, historial de pesajes (con diferencia respecto al anterior, miniatura de la foto y resumen de saneamiento), galería de evolución con las fotos ordenadas por fecha, visor ampliado, vacunaciones con próxima dosis, y formularios para añadir pesajes y vacunas. En móvil incluye el botón **Registrar pesaje** arriba y una barra inferior fija que abre el flujo rápido; el formulario de pesaje embebido aparece antes de la curva, la galería y la tabla.
- **Fotos**: al registrar o editar un pesaje se puede tomar una foto con la cámara trasera o elegirla de la galería; es opcional. Con JavaScript el botón Cámara abre la cámara dentro de la propia página (con permiso del navegador) para no perder el formulario, y usa la cámara del sistema como respaldo; Galería usa el selector nativo. Sin JavaScript se muestra el selector de archivo estándar. Al editarla se puede reemplazar o quitar. Al eliminar un pesaje se borra también su imagen.
- **Sin conexión y borradores**: si se corta la señal, los pesajes, vacunaciones y altas quedan en una cola local (incluida la foto) y se sincronizan solos al volver la conexión, sin duplicar registros. El pesaje rápido y la vacunación rápida guardan un borrador local mientras se escriben o al abrir la cámara; si el teléfono recarga la página, al volver se recuperan los datos y la foto con un aviso para revisarlos o descartarlos.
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
| `GET /dosis` | Editor de fórmulas de dosis por insumo. |
| `POST /dosis/<id>` | Actualiza la fórmula del insumo. |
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
- Las respuestas llevan `Cache-Control: no-store`, cabeceras `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` y una política CSP que solo permite recursos propios y, para imágenes, `data:`, `blob:` y el dominio público de Vercel Blob (sin scripts en línea). La cámara se usa solo al pulsar «Tomar foto», con permiso del navegador y dentro de la página; si no está disponible se recurre al selector nativo. La app no accede al micrófono.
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
