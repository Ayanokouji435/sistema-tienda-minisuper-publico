IF EXISTS (SELECT 1 FROM dbo.venta WHERE efectivo_mixto > 0)
    OR EXISTS (SELECT 1 FROM dbo.orden_cobro WHERE efectivo_mixto > 0)
    THROW 51000, 'Hay pagos mixtos registrados. La reversión perdería el desglose.', 1;
GO
DROP VIEW dbo.v_pagos_venta;
ALTER TABLE dbo.venta DROP CONSTRAINT CK_venta_efectivo, DF_venta_efectivo;
ALTER TABLE dbo.venta DROP COLUMN efectivo_mixto;
ALTER TABLE dbo.orden_cobro DROP CONSTRAINT CK_orden_efectivo, DF_orden_efectivo;
ALTER TABLE dbo.orden_cobro DROP COLUMN efectivo_mixto;
