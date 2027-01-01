IF EXISTS (SELECT 1 FROM dbo.servicio_caja WHERE celular=1)
    THROW 51000, 'Existen recargas registradas. No se puede eliminar su desglose.', 1;
ALTER TABLE dbo.servicio_caja DROP CONSTRAINT ck_servicio_comision, df_servicio_celular, df_servicio_comision;
ALTER TABLE dbo.servicio_caja DROP COLUMN celular, comision;
