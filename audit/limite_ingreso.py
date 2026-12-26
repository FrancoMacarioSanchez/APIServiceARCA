"""Límite de intentos de ingreso fallidos.

Vale para todo lo que pase por `authenticate()`: el login del sistema, el admin de Django y cualquier otro formulario.
Cuenta por usuario y conexión, por conexión (alguien que prueba muchos usuarios) y por usuario desde cualquier
conexión (un ataque repartido entre muchas IP). El mismo archivo está en los otros sistemas de CoreX.

Los contadores van en la caché «ingresos», compartida entre los workers. Si esa carpeta no se puede escribir, sigue
contando en la memoria de cada worker y lo avisa en el log: nunca deja a nadie sin poder entrar.
"""
import hashlib
import ipaddress
import logging
import time

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.core.cache import caches
from django.core.cache.backends.locmem import LocMemCache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection

log = logging.getLogger('corex.ingresos')

VENTANA = 15 * 60          # segundos en que se juntan los fallos y que dura el bloqueo
MAX_USUARIO_IP = 5
MAX_IP = 30                # más alto: un local entero puede salir por la misma conexión
MAX_USUARIO = 50
MENSAJE = 'Demasiados intentos fallidos. Esperá 15 minutos y probá de nuevo.'

_memoria = LocMemCache('ingresos-respaldo', {})


class DemasiadosIntentos(ValidationError):
    """Los formularios de Django la muestran sola; una vista que llame a authenticate() a mano tiene que atraparla."""

    def __init__(self):
        super().__init__(MENSAJE, code='demasiados_intentos')


def ip_de(request):
    """IP real. La cabecera del proxy vale solo si la conexión viene de este servidor (nginx); se toma el último
    valor, que es el que agrega nginx: los anteriores los puede inventar el cliente. '' = no se sabe."""
    remota = request.META.get('REMOTE_ADDR', '')
    try:
        local = ipaddress.ip_address(remota).is_loopback
    except ValueError:     # socket unix: sin dirección
        local = True
    if not local:
        return remota
    cabecera = getattr(settings, 'INGRESOS_CABECERA_IP', 'HTTP_X_FORWARDED_FOR')
    return request.META.get(cabecera, '').split(',')[-1].strip()[:45]


def _k(clave):
    return 'ingresos-' + hashlib.sha256(clave.encode()).hexdigest()


def _leer(clave):
    """(fallos, vence) vigentes de esa clave."""
    k, ahora = _k(clave), time.time()
    try:
        dato = caches['ingresos'].get(k)
    except Exception:  # noqa: BLE001 - una caché rota no puede impedir el ingreso
        log.exception('No se pudo leer la caché de intentos de ingreso')
        dato = None
    dato = max(dato or (0, 0), _memoria.get(k) or (0, 0))
    return dato if dato[1] > ahora else (0, ahora + VENTANA)


def fallos(clave):
    return _leer(clave)[0]


def sumar(clave, tope):
    n, vence = _leer(clave)
    n += 1
    if n >= tope:          # llegó al tope: el bloqueo dura la ventana completa desde este intento
        vence = time.time() + VENTANA
    try:
        caches['ingresos'].set(_k(clave), (n, vence), VENTANA)
    except Exception:  # noqa: BLE001
        log.exception('No se pudo escribir la caché de intentos de ingreso: se cuenta en memoria')
        _memoria.set(_k(clave), (n, vence), VENTANA)
    return n


def borrar(clave):
    _memoria.delete(_k(clave))
    try:
        caches['ingresos'].delete(_k(clave))
    except Exception:  # noqa: BLE001
        log.exception('No se pudo limpiar la caché de intentos de ingreso')


def _claves(request, usuario):
    # Con django-tenants el mismo nombre puede existir en varias empresas
    usuario = f'{getattr(connection, "schema_name", "")}:{str(usuario).strip().lower()[:150]}'
    ip = ip_de(request)
    claves = [(f'ui:{usuario}:{ip}', MAX_USUARIO_IP), (f'u:{usuario}', MAX_USUARIO)]
    if ip:
        claves.append((f'ip:{ip}', MAX_IP))
    return claves


class BackendConLimite(ModelBackend):
    """Va primero en AUTHENTICATION_BACKENDS. ModelBackend queda después solo para que sigan valiendo las sesiones
    abiertas y los `login(..., backend=…ModelBackend)`: con usuario y contraseña nunca se llega a él."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            username = kwargs.get(get_user_model().USERNAME_FIELD)
        if request is None or username is None or password is None:
            return super().authenticate(request, username=username, password=password, **kwargs)
        claves = _claves(request, username)
        if any(fallos(c) >= tope for c, tope in claves):
            raise DemasiadosIntentos()
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is None:
            for c, tope in claves:
                if sumar(c, tope) == tope:
                    log.warning('Ingreso bloqueado por intentos fallidos (%s, ip %s)', c.split(':')[0], ip_de(request) or '?')
            raise PermissionDenied   # corta acá: authenticate() devuelve None sin probar los backends que siguen
        borrar(claves[0][0])
        return user
