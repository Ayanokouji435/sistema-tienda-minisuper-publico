IF EXISTS(SELECT 1 FROM dbo.orden_cobro WHERE terminal_point IS NOT NULL)
    THROW 50001, 'Hay operaciones de Point. No se puede revertir.', 1;
DROP INDEX UX_terminal_point_pendiente ON dbo.orden_cobro;
DROP INDEX UX_orden_intento_point ON dbo.orden_cobro;
ALTER TABLE dbo.orden_cobro DROP COLUMN terminal_point, intento_point;
