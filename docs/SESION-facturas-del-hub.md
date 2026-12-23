# Emitir las facturas del Hub (2026-12-23)

Pedido de Franco: la Facturación del Hub emite sola en ARCA y recupera CAE y número (lado Hub: CoreXit `docs/SESION-facturas-arca.md`).

- Período de servicio y vencimiento de pago, que ARCA exige para servicios (antes solo andaba concepto 1).
- `referencia`: reintentar la misma factura no la duplica; si se cortó la conexión se recupera el CAE con `FECompConsultar`.
- La fecha del comprobante es la de Argentina (antes UTC: después de las 21 salía con fecha del día siguiente).
- Los errores de ARCA al pedir el último número (CUIT sin delegar, punto de venta inválido) se informan y no se sigue.
- Todo es opcional para quien ya usaba la API. Migración `audit.0002`.

**Falta:** merge y deploy (con `migrate`), antes que el Hub. Facturas A y B (discriminar IVA) y notas de crédito no están.
