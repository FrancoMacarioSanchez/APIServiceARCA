from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, generics
from rest_framework.permissions import IsAuthenticated
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import PeticionFacturacion
from .serializers import PeticionFacturacionSerializer, NuevaFacturacionSerializer
from .authentication import StaticApiKeyAuthentication
from arca_engine.client import ErrorIncierto, consultar_comprobante, emitir_factura_arca

# Más que la suma de los timeouts contra ARCA: pasado esto, el pedido ya no está corriendo.
ESPERA_EN_CURSO = timedelta(minutes=3)

class FacturarArqueAPIView(APIView):
    authentication_classes = [StaticApiKeyAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = NuevaFacturacionSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        datos = serializer.validated_data
        referencia = datos['referencia']

        # 1. Si esta factura ya se pidió, primero ver cómo terminó
        if referencia:
            anteriores = PeticionFacturacion.objects.filter(
                sistema_origen=datos['saas'], tenant_id=datos['tenant'], referencia=referencia)
            exito = anteriores.filter(estado='EXITO').first()
            if exito:
                return self._respuesta_exito(exito, status.HTTP_200_OK)
            # Un pedido que quedó a medias (se reinició el servicio) pasa a "sin confirmar"
            anteriores.filter(estado='PENDIENTE', fecha_hora__lt=timezone.now() - ESPERA_EN_CURSO).update(estado='ERROR_RED')
            if anteriores.filter(estado='PENDIENTE').exists():
                return self._en_curso()
            try:
                recuperada = self._recuperar(anteriores)
            except Exception as e:
                return Response({'status': 'error', 'detalle': {'error_interno': str(e), 'incierto': True}},
                                status=status.HTTP_502_BAD_GATEWAY)
            if recuperada:
                return self._respuesta_exito(recuperada, status.HTTP_200_OK)

        # 2. Registrar el pedido antes de llamar a ARCA
        try:
            with transaction.atomic():
                registro = PeticionFacturacion.objects.create(
                    sistema_origen=datos['saas'],
                    tenant_id=datos['tenant'],
                    referencia=referencia,
                    punto_venta=datos['punto_venta'],
                    cuit_emisor=datos['cuit_emisor'],
                    monto_total=datos['monto_total'],
                    payload_recibido=request.data,
                    estado='PENDIENTE'
                )
        except IntegrityError:
            return self._en_curso()

        def guardar_numero(numero):
            registro.numero_intentado = numero
            registro.save(update_fields=['numero_intentado'])

        try:
            # 3. Llamada síncrona al motor de ARCA
            respuesta_arca = emitir_factura_arca(
                payload=datos,
                cuit_emisor=datos['cuit_emisor'],
                punto_venta=datos['punto_venta'],
                antes_de_enviar=guardar_numero,
            )
            registro.respuesta_arca = respuesta_arca
            if respuesta_arca.get("resultado") == "A":
                registro.estado = 'EXITO'
                registro.cae_asignado = respuesta_arca.get("cae")
                http_status = status.HTTP_201_CREATED
            else:
                registro.estado = 'RECHAZO'
                http_status = status.HTTP_400_BAD_REQUEST

        except Exception as e:
            # 4. Timeouts, problemas de certificados o WSAA caído. `incierto`: ARCA pudo haber emitido igual
            registro.estado = 'ERROR_RED'
            registro.respuesta_arca = {"error_interno": str(e), "incierto": isinstance(e, ErrorIncierto)}
            http_status = status.HTTP_502_BAD_GATEWAY

        # 5. Persistir y devolver la respuesta estructurada al sistema origen
        registro.save()
        if registro.estado == 'EXITO':
            return self._respuesta_exito(registro, http_status)
        return Response({
            'status': 'error',
            'detalle': registro.respuesta_arca
        }, status=http_status)

    @staticmethod
    def _en_curso():
        return Response({'status': 'en_curso', 'detalle': {'error_interno': 'Esta factura se está emitiendo.', 'incierto': True}},
                        status=status.HTTP_409_CONFLICT)

    @staticmethod
    def _respuesta_exito(registro, http_status):
        return Response({
            'status': 'ok',
            'cae': registro.cae_asignado,
            'numero': registro.respuesta_arca.get("numero_asignado"),
            'vencimiento_cae': registro.respuesta_arca.get("cae_vencimiento"),
            'fecha_comprobante': registro.respuesta_arca.get("fecha_comprobante"),
            'ambiente': settings.ARCA_AMBIENTE,
            'fecha_registro': registro.fecha_hora
        }, status=http_status)

    @staticmethod
    def _recuperar(anteriores):
        """
        Busca en ARCA las facturas cuyo pedido salió sin respuesta. Si ARCA la emitió, completa el registro y lo
        devuelve; si no la tiene, devuelve None y se puede pedir de nuevo.
        """
        for registro in anteriores.filter(estado='ERROR_RED', numero_intentado__isnull=False):
            enviado = NuevaFacturacionSerializer(data=registro.payload_recibido)
            enviado.is_valid(raise_exception=True)
            enviado = enviado.validated_data
            cbte = consultar_comprobante(registro.cuit_emisor, registro.punto_venta, enviado['tipo_comprobante'],
                                         registro.numero_intentado)
            # El número pudo haberlo tomado otra factura: tiene que coincidir y no ser de otro pedido
            if (cbte and cbte['monto_total'] == registro.monto_total
                    and cbte['doc_tipo'] == enviado['cliente_doc_tipo'] and cbte['doc_nro'] == enviado['cliente_doc_nro']
                    and not PeticionFacturacion.objects.filter(estado='EXITO', cae_asignado=cbte['cae']).exists()):
                registro.estado = 'EXITO'
                registro.cae_asignado = cbte['cae']
                registro.respuesta_arca = {
                    'resultado': 'A', 'cae': cbte['cae'], 'cae_vencimiento': cbte['cae_vencimiento'],
                    'fecha_comprobante': cbte['fecha_comprobante'], 'numero_asignado': registro.numero_intentado,
                    'errores': [], 'recuperado': True,
                }
                registro.save()
                return registro
        return None


class ConsultarBitacoraAPIView(generics.ListAPIView):
    authentication_classes = [StaticApiKeyAuthentication]
    permission_classes = [IsAuthenticated]
    serializer_class = PeticionFacturacionSerializer

    def get_queryset(self):
        queryset = PeticionFacturacion.objects.all()
        params = self.request.query_params
        
        # Filtros exactos
        filtros = {
            'sistema_origen': params.get('saas'),
            'tenant_id': params.get('tenant'),
            'estado': params.get('estado'),
        }
        
        for campo, valor in filtros.items():
            if valor:
                queryset = queryset.filter(**{campo: valor})

        # Filtros por rango de fechas
        if desde := params.get('fecha_desde'):
            if parsed_desde := parse_datetime(desde):
                queryset = queryset.filter(fecha_hora__gte=parsed_desde)
                
        if hasta := params.get('fecha_hasta'):
            if parsed_hasta := parse_datetime(hasta):
                queryset = queryset.filter(fecha_hora__lte=parsed_hasta)

        return queryset
