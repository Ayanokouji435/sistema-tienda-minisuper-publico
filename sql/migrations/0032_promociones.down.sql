IF EXISTS (SELECT 1 FROM dbo.promocion WHERE tipo='PAQUETE' OR hora_inicio<>'00:00' OR hora_fin<>'23:59')
    THROW 51000, 'Hay promociones con horario o paquete.', 1;
ALTER TABLE dbo.promocion DROP CONSTRAINT CK_promocion_tipo, df_promo_inicio, df_promo_fin;
ALTER TABLE dbo.promocion DROP COLUMN hora_inicio,hora_fin;
ALTER TABLE dbo.promocion ADD CONSTRAINT CK_promocion_tipo CHECK(tipo IN ('PORCENTAJE','FIJO','2X1','3X2'));
