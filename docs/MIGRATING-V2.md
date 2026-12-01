# Migración desde portable-v1.8.1

## Cambios incompatibles

- La experiencia normal usa únicamente Tenant ID, Client ID público y código
  de dispositivo. Se eliminaron los modos interactivo, mixto y Client Secret.
- El parámetro PowerShell `-Auth` ya no forma parte del flujo de cliente.
- El Health Score cambió de penalizaciones planas a controles ponderados.
  Scores de versiones 1.x y 2.x no deben compararse como si utilizaran la
  misma metodología.
- `Findings.csv` incluye la nueva columna `control_id`.
- `Assessment_Data.json` incluye `app_version`, `generated_at`,
  `run_metadata` y el desglose completo de `scorecard`.

## Nuevos artefactos

- `Run_Diagnostics.json` resume versión, preflight, fuentes, cobertura,
  confianza y conteos sin incluir tokens ni secretos.
- La webapp exige confirmar el aviso de tratamiento local de metadatos antes
  de iniciar una corrida real.
- El CLI y la webapp exponen `--version`.

## Antes de actualizar

1. Terminar o cancelar cualquier corrida activa.
2. Cerrar la webapp anterior.
3. Conservar los reportes 1.x que requiera la política de retención.
4. Eliminar checkpoints antiguos si no se reanudará una corrida.
5. Instalar el nuevo paquete y reiniciar la webapp.

## Después de actualizar

1. Confirmar que la pantalla muestra `2.0.0-rc.6`.
2. Ejecutar el demo y verificar los siete archivos esperados.
3. Revisar nuevamente permisos y consentimiento de la aplicación.
4. No utilizar scores 1.x como línea base directa del nuevo modelo.
