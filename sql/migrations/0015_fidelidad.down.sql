IF EXISTS (SELECT 1 FROM dbo.monedero) OR EXISTS (SELECT 1 FROM dbo.promocion WHERE tipo IN ('2X1','3X2'))
    THROW 50001, 'Existen monederos o promociones por cantidad. No se puede revertir.', 1;
DROP VIEW dbo.v_monedero;
DROP TABLE dbo.puntos, dbo.monedero;
ALTER TABLE dbo.costo_venta DROP CONSTRAINT DF_costo_puntos;
ALTER TABLE dbo.costo_venta DROP COLUMN puntos_usados;
ALTER TABLE dbo.promocion DROP CONSTRAINT CK_promocion_tipo;
ALTER TABLE dbo.promocion ADD CONSTRAINT CK_promocion_tipo CHECK(tipo IN ('PORCENTAJE','FIJO'));
