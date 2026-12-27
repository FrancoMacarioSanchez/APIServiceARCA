import re
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from arca_engine.models import ArcaToken

from .models import PeticionFacturacion

NS = 'xmlns="http://ar.gov.afip.dif.FEV1/"'
APROBADA = (f'<R {NS}><FeCabResp><Resultado>A</Resultado></FeCabResp><CAE>71234567890123</CAE>'
            '<CAEFchVto>20270102</CAEFchVto></R>')
RECHAZADA = f'<R {NS}><Resultado>R</Resultado><Obs><Code>10015</Code><Msg>DocNro inválido</Msg></Obs></R>'


class FakeArca:
    """WSFE simulado: responde según el método SOAP y guarda lo que se le pidió."""

    def __init__(self, cae=APROBADA, ultimo=7, consulta=None):
        self.cae, self.ultimo, self.consulta = cae, ultimo, consulta
        self.pedidos = []

    def __call__(self, cuerpo, accion):
        metodo = accion.rsplit('/', 1)[1]
        self.pedidos.append((metodo, cuerpo))
        if metodo == 'FECompUltimoAutorizado':
            return self.ultimo if isinstance(self.ultimo, str) else f'<R {NS}><CbteNro>{self.ultimo}</CbteNro></R>'
        respuesta = self.cae if metodo == 'FECAESolicitar' else self.consulta
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    def cuantos(self, metodo):
        return sum(m == metodo for m, _ in self.pedidos)


def comprobante(total='1500.50', doc='20123456789'):
    return (f'<R {NS}><ResultGet><DocTipo>80</DocTipo><DocNro>{doc}</DocNro><CbteFch>20261223</CbteFch>'
            f'<ImpTotal>{total}</ImpTotal><CodAutorizacion>79999999999999</CodAutorizacion><FchVto>20270102</FchVto>'
            '</ResultGet></R>')


NO_EXISTE = f'<R {NS}><Errors><Err><Code>602</Code><Msg>No existen datos</Msg></Err></Errors></R>'


@override_settings(INTERNAL_API_KEYS={'CoreXIT': 'clave-de-test'}, ARCA_AMBIENTE='HOMOLOGACION')
class EmitirTests(TestCase):
    def setUp(self):
        ArcaToken.objects.create(ambiente='HOMOLOGACION', token='t', sign='s', expiracion=timezone.now() + timedelta(hours=5))

    def emitir(self, arca, **extra):
        datos = {'saas': 'corex_hub', 'tenant': 'cliente-1', 'punto_venta': 3, 'cuit_emisor': '20111111112',
                 'monto_total': '1500.50', 'concepto': 2, 'cliente_doc_tipo': 80, 'cliente_doc_nro': 20123456789,
                 'referencia': 'factura-1', 'servicio_desde': '2026-12-01', 'servicio_hasta': '2026-12-31',
                 'vencimiento_pago': '2027-01-05', **extra}
        with patch('arca_engine.client.solicitar_wsfe', arca):
            return self.client.post('/api/v1/billing/emitir/', datos, content_type='application/json',
                                    headers={'X-Api-Key': 'clave-de-test'})

    def test_servicios_informa_el_periodo_y_devuelve_cae_y_numero(self):
        arca = FakeArca()
        r = self.emitir(arca, fecha_comprobante='2026-12-23')
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual((d['cae'], d['numero'], d['vencimiento_cae'], d['fecha_comprobante'], d['ambiente']),
                         ('71234567890123', 8, '20270102', '20261223', 'HOMOLOGACION'))
        xml = arca.pedidos[-1][1]
        for campo, valor in (('FchServDesde', '20261201'), ('FchServHasta', '20261231'), ('FchVtoPago', '20270105'),
                             ('CbteFch', '20261223'), ('ImpTotal', '1500.50'), ('CbteDesde', '8')):
            self.assertIn(f'<ar:{campo}>{valor}</ar:{campo}>', xml)

    def test_pedido_anterior_sin_campos_nuevos_sigue_igual(self):
        arca = FakeArca()
        with patch('arca_engine.client.solicitar_wsfe', arca):
            r = self.client.post('/api/v1/billing/emitir/', {
                'saas': 'NexoRetail', 'tenant': 'x', 'punto_venta': 1, 'cuit_emisor': '20111111112', 'monto_total': '10'},
                content_type='application/json', headers={'X-Api-Key': 'clave-de-test'})
        self.assertEqual(r.status_code, 201)
        self.assertNotIn('FchServDesde', arca.pedidos[-1][1])
        self.assertTrue(re.search(r'<ar:Concepto>1<', arca.pedidos[-1][1]))

    def test_factura_a_discrimina_iva(self):
        arca = FakeArca()
        r = self.emitir(arca, tipo_comprobante=1, concepto=1, monto_total='231.50', cliente_condicion_iva=1,
                        iva=[{'id': 5, 'base': '100.00', 'importe': '21.00'}, {'id': 4, 'base': '100.00', 'importe': '10.50'}])
        self.assertEqual(r.status_code, 201, r.content)
        xml = arca.pedidos[-1][1]
        for campo, valor in (('CbteTipo', 1), ('ImpTotal', '231.50'), ('ImpNeto', '200.00'), ('ImpIVA', '31.50')):
            self.assertIn(f'<ar:{campo}>{valor}</ar:{campo}>', xml)
        self.assertIn('<ar:Iva><ar:AlicIva><ar:Id>5</ar:Id><ar:BaseImp>100.00</ar:BaseImp><ar:Importe>21.00</ar:Importe></ar:AlicIva>', xml)

    def test_nota_de_credito_b_lleva_la_factura_asociada(self):
        arca = FakeArca()
        r = self.emitir(arca, tipo_comprobante=8, monto_total='121', iva=[{'id': 5, 'base': '100', 'importe': '21'}],
                        asociado={'tipo': 6, 'punto_venta': 3, 'numero': 4, 'fecha': '2026-12-20'})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertIn('<ar:CbtesAsoc><ar:CbteAsoc><ar:Tipo>6</ar:Tipo><ar:PtoVta>3</ar:PtoVta><ar:Nro>4</ar:Nro>'
                      '<ar:Cuit>20111111112</ar:Cuit><ar:CbteFch>20261220</ar:CbteFch>', arca.pedidos[-1][1])

    def test_datos_de_iva_o_notas_mal_armados_no_llegan_a_arca(self):
        arca = FakeArca()
        bien = [{'id': 5, 'base': '100', 'importe': '21'}]
        for extra, campo in (({'tipo_comprobante': 1}, 'iva'), ({'tipo_comprobante': 11, 'iva': bien}, 'iva'),
                             ({'tipo_comprobante': 6, 'iva': bien, 'monto_total': '120'}, 'monto_total'),
                             ({'tipo_comprobante': 6, 'iva': [{'id': 5, 'base': '100', 'importe': '10'}], 'monto_total': '110'}, 'iva'),
                             ({'tipo_comprobante': 6, 'iva': bien * 2, 'monto_total': '242'}, 'iva'),
                             ({'tipo_comprobante': 13}, 'asociado'), ({'tipo_comprobante': 'A'}, 'tipo_comprobante'),
                             ({'tipo_comprobante': 13, 'asociado': {'tipo': 6, 'punto_venta': 1, 'numero': 1}}, 'asociado')):
            r = self.emitir(arca, **extra)
            self.assertEqual(r.status_code, 400, extra)
            self.assertIn(campo, r.json(), extra)
        self.assertEqual(arca.pedidos, [])

    def test_repetir_la_referencia_devuelve_la_misma_factura(self):
        arca = FakeArca()
        self.emitir(arca)
        r = self.emitir(arca)
        self.assertEqual((r.status_code, r.json()['numero']), (200, 8))
        self.assertEqual(arca.cuantos('FECAESolicitar'), 1)

    def test_corte_despues_de_enviar_recupera_el_cae(self):
        arca = FakeArca(cae=TimeoutError('timeout'), consulta=comprobante())
        r = self.emitir(arca)
        self.assertEqual((r.status_code, r.json()['detalle']['incierto']), (502, True))
        r = self.emitir(arca)
        self.assertEqual((r.status_code, r.json()['cae'], r.json()['numero']), (200, '79999999999999', 8))
        self.assertEqual(arca.cuantos('FECAESolicitar'), 1)

    def test_corte_y_arca_no_la_tiene_se_emite_de_nuevo(self):
        self.emitir(FakeArca(cae=TimeoutError('timeout')))
        for consulta in (NO_EXISTE, comprobante(total='99.00')):  # no existe, o el número lo tomó otra factura
            with self.subTest(consulta=consulta[:60]):
                PeticionFacturacion.objects.exclude(estado='ERROR_RED').delete()
                self.assertEqual(self.emitir(FakeArca(ultimo=8, consulta=consulta)).json()['numero'], 9)

    def test_si_no_se_puede_consultar_no_emite(self):
        self.emitir(FakeArca(cae=TimeoutError('timeout')))
        arca = FakeArca(consulta=TimeoutError('timeout'))
        r = self.emitir(arca)
        self.assertEqual((r.status_code, r.json()['detalle']['incierto']), (502, True))
        self.assertEqual(arca.cuantos('FECAESolicitar'), 0)

    def test_pedido_en_curso_no_emite_y_uno_viejo_se_consulta(self):
        self.emitir(FakeArca(cae=TimeoutError('timeout')))
        PeticionFacturacion.objects.update(estado='PENDIENTE')
        arca = FakeArca(consulta=comprobante())
        self.assertEqual(self.emitir(arca).status_code, 409)
        self.assertEqual(arca.pedidos, [])
        PeticionFacturacion.objects.update(fecha_hora=timezone.now() - timedelta(minutes=5))
        self.assertEqual(self.emitir(arca).json()['cae'], '79999999999999')

    def test_rechazo_informa_el_motivo_y_se_puede_corregir(self):
        r = self.emitir(FakeArca(cae=RECHAZADA))
        self.assertEqual((r.status_code, r.json()['detalle']['errores']), (400, ['Obs 10015: DocNro inválido']))
        self.assertEqual(self.emitir(FakeArca()).status_code, 201)

    def test_cuit_sin_delegacion_no_llega_a_pedir_el_cae(self):
        arca = FakeArca(ultimo=f'<R {NS}><CbteNro>0</CbteNro><Errors><Err><Code>600</Code><Msg>No autorizado</Msg></Err></Errors></R>')
        r = self.emitir(arca)
        self.assertEqual((r.status_code, r.json()['detalle']['incierto']), (502, False))
        self.assertIn('600', r.json()['detalle']['error_interno'])
        self.assertEqual(arca.cuantos('FECAESolicitar'), 0)


class ClavesTests(TestCase):
    """Con una clave de estas se emiten facturas: sin configurarla, ese sistema no entra."""

    def pedir(self, clave):
        return self.client.get('/api/v1/billing/bitacora/', headers={'X-Api-Key': clave}).status_code

    @override_settings(INTERNAL_API_KEYS={'CoreXIT': 'clave-de-test', 'Avany': ''})
    def test_solo_entra_una_clave_configurada(self):
        self.assertEqual(self.pedir('clave-de-test'), 200)
        for clave in ('', ' ', 'otra', 'ñandú', 'clave-segura-core-dev'):
            self.assertIn(self.pedir(clave), (401, 403), clave)
