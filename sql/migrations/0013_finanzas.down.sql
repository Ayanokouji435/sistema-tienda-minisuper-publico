IF EXISTS (SELECT 1 FROM dbo.mov_financiero) OR EXISTS (SELECT 1 FROM dbo.conciliacion)
   OR EXISTS (SELECT 1 FROM dbo.linea_credito) OR EXISTS (SELECT 1 FROM dbo.condicion_compra)
   OR EXISTS (SELECT 1 FROM dbo.costo_venta WHERE estimado=0)
    THROW 50001, 'Hay datos financieros registrados. No se puede revertir.', 1;
GO
ALTER VIEW dbo.v_ventas_netas AS
SELECT id_venta,fecha,total,1 AS transacciones FROM dbo.venta
UNION ALL
SELECT id_venta,fecha,-(efectivo+electronico),0 FROM dbo.devolucion;
GO
ALTER VIEW dbo.v_caja_neta AS
SELECT id_venta,fecha,id_empleado,metodo_pago,total FROM dbo.v_pagos_venta
UNION ALL
SELECT id_venta,fecha,id_empleado,'EFECTIVO',-efectivo FROM dbo.devolucion WHERE efectivo>0
UNION ALL
SELECT d.id_venta,d.fecha,d.id_empleado,v.metodo_pago,-d.electronico
FROM dbo.devolucion d JOIN dbo.venta v ON d.id_venta=v.id_venta WHERE d.electronico>0;
GO
DROP VIEW dbo.v_saldo_cliente,dbo.v_saldo_proveedor,dbo.v_costo_neto;
DROP TABLE dbo.conciliacion,dbo.mov_financiero,dbo.condicion_compra,dbo.linea_credito,dbo.costo_venta;
ALTER TABLE dbo.devolucion DROP CONSTRAINT DF_devolucion_credito, CK_devolucion_credito;
ALTER TABLE dbo.devolucion DROP COLUMN credito;
