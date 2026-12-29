-- El total de la orden es únicamente el importe solicitado al proveedor.
ALTER TABLE dbo.orden_cobro ADD efectivo_mixto DECIMAL(12,2) NOT NULL
    CONSTRAINT DF_orden_efectivo DEFAULT 0
    CONSTRAINT CK_orden_efectivo CHECK (efectivo_mixto >= 0);
ALTER TABLE dbo.venta ADD efectivo_mixto DECIMAL(12,2) NOT NULL
    CONSTRAINT DF_venta_efectivo DEFAULT 0;
GO
ALTER TABLE dbo.venta ADD CONSTRAINT CK_venta_efectivo CHECK (
    efectivo_mixto = 0 OR (
        metodo_pago IS NOT NULL AND metodo_pago IN ('TARJETA','TRANSFERENCIA')
        AND efectivo_mixto > 0 AND efectivo_mixto < total
    )
);
GO
CREATE VIEW dbo.v_pagos_venta AS
SELECT id_venta, fecha, id_empleado, metodo_pago, total - efectivo_mixto AS total
FROM dbo.venta
UNION ALL
SELECT id_venta, fecha, id_empleado, 'EFECTIVO', efectivo_mixto
FROM dbo.venta WHERE efectivo_mixto > 0;
