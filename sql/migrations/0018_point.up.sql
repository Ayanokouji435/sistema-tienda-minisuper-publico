-- Conservar la terminal y el intento antes de contactar a Mercado Pago.
ALTER TABLE dbo.orden_cobro ADD terminal_point VARCHAR(120) NULL, intento_point UNIQUEIDENTIFIER NULL;
GO
CREATE UNIQUE INDEX UX_orden_intento_point ON dbo.orden_cobro(intento_point) WHERE intento_point IS NOT NULL;
CREATE UNIQUE INDEX UX_terminal_point_pendiente ON dbo.orden_cobro(terminal_point)
WHERE terminal_point IS NOT NULL AND estado='PENDIENTE';
