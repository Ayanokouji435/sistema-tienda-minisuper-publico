ALTER TABLE dbo.servicio_caja ADD
    celular BIT NOT NULL CONSTRAINT df_servicio_celular DEFAULT 0,
    comision DECIMAL(12,2) NOT NULL CONSTRAINT df_servicio_comision DEFAULT 0;
GO
ALTER TABLE dbo.servicio_caja ADD CONSTRAINT ck_servicio_comision
    CHECK (comision>=0 AND (celular=1 OR comision=0));
