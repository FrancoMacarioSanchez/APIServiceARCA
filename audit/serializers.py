from decimal import Decimal

from rest_framework import serializers
from .models import PeticionFacturacion

FACTURAS_C = (11, 12, 13)
DISCRIMINAN_IVA = (1, 2, 3, 6, 7, 8)            # A y B, con sus notas de débito y de crédito
NOTAS = {2: 1, 3: 1, 7: 6, 8: 6, 12: 11, 13: 11}   # nota -> factura que corrige
ALICUOTAS = {3: Decimal('0'), 4: Decimal('10.5'), 5: Decimal('21'), 6: Decimal('27'), 8: Decimal('5'), 9: Decimal('2.5')}
CENTAVO = Decimal('0.01')


class AlicuotaSerializer(serializers.Serializer):
    id = serializers.ChoiceField(choices=list(ALICUOTAS))
    base = serializers.DecimalField(max_digits=15, decimal_places=2, min_value=Decimal('0'))
    importe = serializers.DecimalField(max_digits=15, decimal_places=2, min_value=Decimal('0'))


class AsociadoSerializer(serializers.Serializer):
    """La factura que corrige una nota de crédito o de débito."""
    tipo = serializers.IntegerField()
    punto_venta = serializers.IntegerField(min_value=1)
    numero = serializers.IntegerField(min_value=1)
    fecha = serializers.DateField(required=False)

class NuevaFacturacionSerializer(serializers.Serializer):
    saas = serializers.CharField(max_length=50)
    tenant = serializers.CharField(max_length=100)
    punto_venta = serializers.IntegerField()
    cuit_emisor = serializers.CharField(max_length=15)
    monto_total = serializers.DecimalField(max_digits=15, decimal_places=2)
    
    concepto = serializers.IntegerField(default=1)
    cliente_doc_tipo = serializers.IntegerField(default=99)
    cliente_doc_nro = serializers.IntegerField(default=0)
    tipo_comprobante = serializers.ChoiceField(choices=[*DISCRIMINAN_IVA, *FACTURAS_C], default=11)
    # A y B: detalle por alícuota. En C no va. El neto y el IVA se suman de acá.
    iva = AlicuotaSerializer(many=True, required=False, default=list)
    # Notas de crédito y de débito
    asociado = AsociadoSerializer(required=False, allow_null=True, default=None)
    # Nuevo campo obligatorio para la RG 5616
    cliente_condicion_iva = serializers.IntegerField(default=5)

    # Opcionales. `referencia` hace que reintentar la misma factura no la emita dos veces.
    referencia = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    fecha_comprobante = serializers.DateField(required=False)
    # Período y vencimiento: ARCA los exige cuando el concepto es 2 (servicios) o 3 (productos y servicios)
    servicio_desde = serializers.DateField(required=False)
    servicio_hasta = serializers.DateField(required=False)
    vencimiento_pago = serializers.DateField(required=False)

    def validate(self, datos):
        tipo, iva = datos['tipo_comprobante'], datos['iva']
        if tipo in FACTURAS_C and iva:
            raise serializers.ValidationError({'iva': 'Los comprobantes C no discriminan IVA.'})
        if tipo in DISCRIMINAN_IVA:
            if not iva:
                raise serializers.ValidationError({'iva': 'Los comprobantes A y B necesitan el detalle de IVA por alícuota.'})
            if len({a['id'] for a in iva}) != len(iva):
                raise serializers.ValidationError({'iva': 'Hay una alícuota repetida: sumalas en una sola.'})
            for a in iva:
                # Se tolera el redondeo por renglón, igual que ARCA
                esperado = a['base'] * ALICUOTAS[a['id']] / 100
                if abs(esperado - a['importe']) > max(CENTAVO * 10, a['base'] * Decimal('0.0001')):
                    raise serializers.ValidationError({'iva': f'El IVA de la alícuota {ALICUOTAS[a["id"]]} % no corresponde a su base.'})
            if sum(a['base'] + a['importe'] for a in iva) != datos['monto_total']:
                raise serializers.ValidationError({'monto_total': 'No coincide con la suma de bases e IVA.'})
        asociado = datos['asociado']
        if tipo in NOTAS and (not asociado or asociado['tipo'] != NOTAS[tipo]):
            raise serializers.ValidationError({'asociado': 'La nota necesita los datos de la factura que corrige, de la misma letra.'})
        if tipo not in NOTAS and asociado:
            raise serializers.ValidationError({'asociado': 'Solo va en notas de crédito y de débito.'})
        return datos


class PeticionFacturacionSerializer(serializers.ModelSerializer):
    """
    Serializa el modelo para la consulta de la bitácora (GET).
    """
    class Meta:
        model = PeticionFacturacion
        fields = '__all__'
        read_only_fields = ('fecha_hora', 'cae_asignado', 'respuesta_arca', 'estado')
