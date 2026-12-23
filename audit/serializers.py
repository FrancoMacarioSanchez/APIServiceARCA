from rest_framework import serializers
from .models import PeticionFacturacion

class NuevaFacturacionSerializer(serializers.Serializer):
    saas = serializers.CharField(max_length=50)
    tenant = serializers.CharField(max_length=100)
    punto_venta = serializers.IntegerField()
    cuit_emisor = serializers.CharField(max_length=15)
    monto_total = serializers.DecimalField(max_digits=15, decimal_places=2)
    
    concepto = serializers.IntegerField(default=1)
    cliente_doc_tipo = serializers.IntegerField(default=99)
    cliente_doc_nro = serializers.IntegerField(default=0)
    tipo_comprobante = serializers.IntegerField(default=11)
    # Nuevo campo obligatorio para la RG 5616
    cliente_condicion_iva = serializers.IntegerField(default=5)

    # Opcionales. `referencia` hace que reintentar la misma factura no la emita dos veces.
    referencia = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    fecha_comprobante = serializers.DateField(required=False)
    # Período y vencimiento: ARCA los exige cuando el concepto es 2 (servicios) o 3 (productos y servicios)
    servicio_desde = serializers.DateField(required=False)
    servicio_hasta = serializers.DateField(required=False)
    vencimiento_pago = serializers.DateField(required=False)

class PeticionFacturacionSerializer(serializers.ModelSerializer):
    """
    Serializa el modelo para la consulta de la bitácora (GET).
    """
    class Meta:
        model = PeticionFacturacion
        fields = '__all__'
        read_only_fields = ('fecha_hora', 'cae_asignado', 'respuesta_arca', 'estado')
