# Sesión: seguridad e intentos de ingreso (2026-12-25)

Pedido de Franco: «Quiero que revises la seguridad de los sistemas, agregues limites de intento de login». Rama `Claude`.

## Límite de intentos de ingreso
`audit/limite_ingreso.py` es el primer backend de `AUTHENTICATION_BACKENDS`, así que cubre el admin.

| Se cuenta por | Fallos | Bloqueo |
|---|---|---|
| Usuario y conexión | 5 | 15 minutos |
| Conexión (cualquier usuario) | 30 | 15 minutos |
| Usuario (desde cualquier conexión) | 50 | 15 minutos |

- Entrar bien vuelve a cero la cuenta de ese usuario en esa conexión. Las sesiones ya abiertas no se cortan.
- Los contadores están en la caché `ingresos`, en `.cache/ingresos` (se cambia con `INGRESOS_CACHE_DIR`), compartida por todos los workers. Si esa carpeta no se puede escribir, cuenta en la memoria de cada proceso y lo deja en el log: nunca impide entrar.
- La IP sale de `HTTP_X_FORWARDED_FOR` solo si el pedido llega desde el nginx local.
- Para desbloquear a alguien antes de tiempo: borrar los archivos de esa carpeta.

## Otros cambios
- Sin configurar las claves de API, valían unas de ejemplo que están en el código. Ahora un sistema sin clave configurada no entra, y la comparación es de tiempo constante.
- `DEBUG` es False si no se indica, y `DJANGO_SECRET_KEY` es obligatoria fuera de desarrollo. Las cookies van solo por https.
- `requirements.txt` pasó a UTF-8, con Django 6.1.4, certifi y sqlparse actualizados.

## Pruebas
18 tests OK.

## Falta
- **Antes del deploy**: `/etc/apiservicearca.env` tiene que tener `DJANGO_SECRET_KEY`, `API_KEY_COREXIT`, `API_KEY_NEXORETAIL` y `API_KEY_AVANY`. Sin la primera no arranca; sin las otras, ese sistema recibe 401 y no factura. Para desarrollo hace falta `DJANGO_DEBUG=1`.
- Merge a `main` y deploy, con orden de Franco.
