# APIServiceARCA

Servicio interno de CoreX que emite comprobantes en ARCA (WSFEv1). Lo usan los otros sistemas por API.

## Emitir: `POST /api/v1/billing/emitir/`

Cabecera `X-Api-Key` con la clave del sistema (`API_KEY_COREXIT`, `API_KEY_NEXORETAIL`, `API_KEY_GESTIONAR`, `API_KEY_AVANY` en el entorno).

| Campo | |
|---|---|
| `saas`, `tenant` | Sistema y cliente de origen |
| `cuit_emisor`, `punto_venta`, `monto_total` | Obligatorios |
| `tipo_comprobante` | 11 = Factura C (por defecto). Facturas A 1, B 6; notas de débito A 2, B 7, C 12; notas de crédito A 3, B 8, C 13 |
| `iva` | Obligatorio en A y B: lista de `{"id", "base", "importe"}` por alícuota (3 = 0 %, 4 = 10,5 %, 5 = 21 %, 6 = 27 %, 8 = 5 %, 9 = 2,5 %). La suma tiene que dar `monto_total` |
| `asociado` | Obligatorio en notas: `{"tipo", "punto_venta", "numero", "fecha"}` de la factura que corrigen |
| `concepto` | 1 productos (por defecto), 2 servicios, 3 ambos |
| `servicio_desde`, `servicio_hasta`, `vencimiento_pago` | ISO. Se informan con concepto 2 o 3; sin dato, el día del comprobante |
| `cliente_doc_tipo`, `cliente_doc_nro`, `cliente_condicion_iva` | Por defecto, consumidor final sin identificar |
| `fecha_comprobante` | ISO. Por defecto, hoy en Argentina |
| `referencia` | Recomendado: identificador único de la factura en el sistema de origen |

Con `referencia`, repetir el pedido nunca emite dos veces: si ya salió devuelve la misma factura, y si se cortó la
conexión con ARCA consulta el número intentado y recupera el CAE.

| Respuesta | |
|---|---|
| 201 / 200 | `cae`, `numero`, `vencimiento_cae`, `fecha_comprobante`, `ambiente` (200 = ya estaba emitida) |
| 400 | ARCA la rechazó (`detalle.errores`) o faltan datos |
| 409 | Esa `referencia` se está emitiendo en este momento |
| 502 | Sin respuesta de ARCA. `detalle.incierto: true` = pudo haberse emitido: repetir con la misma `referencia` |

`ARCA_AMBIENTE` es `HOMOLOGACION` por defecto (CAE de prueba, sin validez fiscal); en producción va `PRODUCCION`.
El `cuit_emisor` tiene que haber delegado el servicio de factura electrónica al CUIT del certificado.

Tests: `python manage.py test`.
