"""Límite de intentos de ingreso (audit.limite_ingreso)."""
from unittest import mock

from django.contrib.auth import authenticate, get_user_model
from django.core.cache import caches
from django.test import RequestFactory, TestCase

from audit.limite_ingreso import MAX_IP, MAX_USUARIO, MAX_USUARIO_IP, DemasiadosIntentos, _memoria, ip_de

CLAVE = 'Clave-larga-934'


class LimiteIngresoTests(TestCase):
    def setUp(self):
        super().setUp()
        caches['ingresos'].clear()
        _memoria.clear()
        U = get_user_model()
        self.campo = U.USERNAME_FIELD
        self.nombre = 'ana@ejemplo.com' if self.campo == 'email' else 'ana'
        u = U(**{self.campo: self.nombre})
        u.set_password(CLAVE)
        u.save()
        self.addCleanup(caches['ingresos'].clear)

    def probar(self, clave, ip='200.1.1.1', usuario=None):
        r = RequestFactory().post('/', REMOTE_ADDR=ip)
        return authenticate(r, username=usuario or self.nombre, password=clave)

    def test_bloquea_aunque_despues_ponga_la_clave_correcta(self):
        for _ in range(MAX_USUARIO_IP):
            self.assertIsNone(self.probar('mala'))
        with self.assertRaises(DemasiadosIntentos):
            self.probar(CLAVE)
        self.assertIsNotNone(self.probar(CLAVE, ip='200.1.1.2'))   # el dueño entra desde otra conexión

    def test_entrar_bien_vuelve_a_cero(self):
        for _ in range(3):
            for _ in range(MAX_USUARIO_IP - 1):
                self.assertIsNone(self.probar('mala'))
            self.assertIsNotNone(self.probar(CLAVE))

    def test_muchos_usuarios_desde_una_conexion(self):
        for i in range(MAX_IP):
            self.probar('mala', usuario=f'usuario{i}')
        with self.assertRaises(DemasiadosIntentos):
            self.probar(CLAVE)

    def test_un_usuario_desde_muchas_conexiones(self):
        with mock.patch('audit.limite_ingreso.MAX_USUARIO', 6):
            for i in range(6):
                self.probar('mala', ip=f'200.1.2.{i}')
            with self.assertRaises(DemasiadosIntentos):
                self.probar(CLAVE, ip='200.1.3.1')
        self.assertGreater(MAX_USUARIO, MAX_USUARIO_IP)

    def test_vence_solo(self):
        for _ in range(MAX_USUARIO_IP):
            self.probar('mala')
        import time
        with mock.patch('audit.limite_ingreso.time.time', return_value=time.time() + 901):
            self.assertIsNotNone(self.probar(CLAVE))

    def test_la_ip_no_se_puede_inventar(self):
        with self.settings(INGRESOS_CABECERA_IP='HTTP_X_FORWARDED_FOR'):
            r = RequestFactory().get('/', REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_FOR='1.1.1.1, 200.5.5.5')
            self.assertEqual(ip_de(r), '200.5.5.5')
            r = RequestFactory().get('/', REMOTE_ADDR='200.9.9.9', HTTP_X_FORWARDED_FOR='1.1.1.1')
            self.assertEqual(ip_de(r), '200.9.9.9')

    def test_con_la_cache_rota_se_sigue_entrando_y_contando(self):
        rota = mock.MagicMock()
        rota.get.side_effect = rota.set.side_effect = rota.delete.side_effect = OSError('sin permiso')
        with mock.patch('audit.limite_ingreso.caches', {'ingresos': rota}), self.assertLogs('corex.ingresos', 'ERROR'):
            self.assertIsNotNone(self.probar(CLAVE, ip='200.7.7.7'))
            for _ in range(MAX_USUARIO_IP):
                self.probar('mala', ip='200.7.7.7')
            with self.assertRaises(DemasiadosIntentos):
                self.probar(CLAVE, ip='200.7.7.7')
    def test_la_pantalla_avisa_del_bloqueo(self):
        for _ in range(MAX_USUARIO_IP):
            r = self.client.post('/admin/login/', {'username': self.nombre, 'password': 'mala'})
            self.assertNotContains(r, 'Demasiados intentos')
        r = self.client.post('/admin/login/', {'username': self.nombre, 'password': CLAVE})
        self.assertContains(r, 'Demasiados intentos')
        self.assertNotIn('_auth_user_id', self.client.session)
