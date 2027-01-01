ALTER TABLE dbo.promocion ADD
    hora_inicio CHAR(5) NOT NULL CONSTRAINT df_promo_inicio DEFAULT '00:00',
    hora_fin CHAR(5) NOT NULL CONSTRAINT df_promo_fin DEFAULT '23:59';
ALTER TABLE dbo.promocion DROP CONSTRAINT CK_promocion_tipo;
ALTER TABLE dbo.promocion ADD CONSTRAINT CK_promocion_tipo
    CHECK(tipo IN ('PORCENTAJE','FIJO','2X1','3X2','PAQUETE'));
