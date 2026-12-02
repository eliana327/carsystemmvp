# Carsystem MVP (nivel alto) — FastAPI + SQLite
**Arranque:** copia `.env.example` a `.env`, ajusta las claves y ejecuta `iniciar.bat` (Windows) o `./iniciar.sh`. Abre http://localhost:8000. Si no hay `.env`, las claves de prueba se imprimen en consola al primer arranque.
**Pruebas:** `python -m pytest` (16: 5 de precio, rol, validación, stock, restricción de la base).

## Qué falta cargar (datos del caso que no estaban en el HTML)
- `data/referencias.csv`: las 12 referencias (`sku,nombre,marca,linea,anio,precio,costo,stock,stock_min`). Sin ellas no hay catálogo.
- `data/clientes.csv` trae solo `id` y autorización; falta `tipo` (taller/particular).
- `data/campanas.csv`: confirmar a qué código del expediente (CMP-01/02) corresponde baterías y frenos.
- `reglas` (margen mínimo, descuento de taller, oferta de inauguración): valores de EJEMPLO en `app/main.py`; E-Commerce los define.

## Dónde se ve cada control (el jurado verifica dos)
| Control | Evidencia |
|---|---|
| 1 Acceso autenticado | `/api/login`, `user()`; sin token → 401 (`test_sin_login`) |
| 2 Permisos por rol | `need()`; el cliente no ve costo ni cambia precio (`test_cliente_*`) |
| 3 Validación de entradas | modelos Pydantic, consultas parametrizadas, CHECK en SQLite |
| 4 Secretos | `.env` ignorado por git; claves con PBKDF2; Gemini solo en el servidor |
| 5 Solo datos del caso | `data/*.csv` extraídos del expediente |
| 6 Trazabilidad | tabla `auditoria` (usuario, hora, acción) |
| 7 Respaldo | copiar `carsystem.db` (probar restauración y documentarla) |
| 8 Límites de la IA | `clasificar()`: solo redacta y se filtran precios; no cierra ni fija precio |

Pendiente: seguimiento (Make), base de conocimiento, RFM, `docs/*`, `.pbix`, piezas en Canva.
