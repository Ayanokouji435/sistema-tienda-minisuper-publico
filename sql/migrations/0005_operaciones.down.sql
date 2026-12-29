-- Conservar facturas y unidades registradas, incluso si las columnas ya existían.
DROP PROCEDURE IF EXISTS dbo.sp_registrar_compra;
DROP TRIGGER IF EXISTS dbo.trg_alta_compra_minisuper;
DROP TRIGGER IF EXISTS dbo.trg_alta_venta_minisuper;
