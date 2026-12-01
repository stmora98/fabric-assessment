# Guía para el primer piloto con cliente

## Alcance

Esta Release Candidate ejecuta un assessment de solo lectura sobre metadatos de
Microsoft Fabric y Power BI. El resultado es una fotografía de postura y no una
certificación normativa ni una auditoría de datos de negocio.

## Antes de la sesión

1. Confirmar el Tenant ID y el Client ID de la aplicación aprobada.
2. Confirmar los permisos descritos en `PERMISSIONS.md`.
3. Usar una cuenta autorizada del tenant para el código de dispositivo.
4. Definir una carpeta local para los resultados. Evitar OneDrive cuando sea
   posible para reducir bloqueos de sincronización.
5. Confirmar que el equipo puede alcanzar:
   - `login.microsoftonline.com`
   - `api.powerbi.com`
   - `api.fabric.microsoft.com`
6. Acordar quién custodiará y eliminará los resultados.

## Validación de instalación

Extraer `fabric-tenant-assessment-portable-2.0.0-rc.6.zip` en una carpeta
local y ejecutar los comandos desde esa carpeta.

```powershell
python --version
.\scripts\run-assessment.ps1 -Demo
```

La prueba es exitosa cuando se genera una carpeta bajo `out\` con:

- `Assessment_Report.html`
- `Executive_Summary.html`
- `Stakeholder_Summary.html`
- `Assessment_Data.json`
- `Findings.csv`
- `Capacity_Workloads.csv`
- `Run_Diagnostics.json`

## Ejecución guiada

```powershell
.\scripts\run-assessment.ps1 `
  -TenantId "<tenant-guid>" `
  -ClientId "<application-guid>"
```

La persona autorizada completa el código de dispositivo. El preflight valida
identificadores, escritura local, conectividad, checkpoints y el archivo de
Capacity Events cuando se proporciona.

## Criterios de aceptación del piloto

- Todas las fuentes principales completan o explican claramente su limitación.
- El reporte muestra versión, cobertura, confianza y metodología del score.
- No se guardan tokens, secretos ni contenido de negocio.
- El archivo `Run_Diagnostics.json` permite explicar errores sin credenciales.
- Los hallazgos se revisan con el cliente antes de distribuir el reporte.

## Cierre y eliminación

1. Entregar únicamente los archivos acordados con el cliente.
2. No subir la carpeta `out\` a repositorios ni servicios no autorizados.
3. Eliminar checkpoints después de una corrida exitosa.
4. Aplicar la política de retención del cliente a reportes, CSV y JSON.
5. Eliminar copias locales y ZIP temporales cuando finalice el engagement.
