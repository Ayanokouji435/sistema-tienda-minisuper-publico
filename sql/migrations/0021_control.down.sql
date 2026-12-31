IF EXISTS (SELECT 1 FROM dbo.asistencia) OR EXISTS (SELECT 1 FROM dbo.turno_caja WHERE ciego=1 OR arqueo IS NOT NULL)
    THROW 51000, 'Hay registros de asistencia o arqueos. No se puede revertir sin perder información.', 1;
DROP TABLE dbo.asistencia;
ALTER TABLE dbo.turno_caja DROP CONSTRAINT CK_turno_arqueo, DF_turno_ciego;
ALTER TABLE dbo.turno_caja DROP COLUMN arqueo, ciego;
DELETE dbo.app_config WHERE clave='cierre_ciego';
