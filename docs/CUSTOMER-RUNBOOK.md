# Runbook para ejecutar el assessment en un cliente

## Qué debe preparar el cliente

El cliente no necesita desplegar servicios de Azure para una ejecución puntual.
Solo debe:

1. Tener Microsoft Fabric o Power BI en el tenant que se evaluará.
2. Designar un usuario con rol **Fabric Administrator** o **Power BI Administrator**.
3. Aprobar la app registration multi-tenant del assessment en Entra ID.
4. Permitir los scopes delegados de solo lectura documentados en
   [`PERMISSIONS.md`](PERMISSIONS.md).
5. Tener acceso a Azure Portal y Cloud Shell.

## Ejecución

1. Abrir Azure Portal y seleccionar **Cloud Shell > PowerShell**.
2. Ejecutar:

   ```powershell
   git clone --branch main --single-branch --depth 1 `
     https://github.com/cesaru_microsoft/fabric-tenant-assessment-portable.git `
     fabric-tenant-assessment-portable
   Set-Location fabric-tenant-assessment-portable
   .\scripts\run-assessment.ps1 `
     -TenantId "<CUSTOMER_TENANT_ID>" `
     -ClientId "<APP_CLIENT_ID>"
   ```

3. Revisar el preflight. Si falla por Client ID, permisos o formato del tenant,
   corregirlo antes de continuar.
4. Cuando aparezca el mensaje de device code, abrir la URL indicada en otra
   pestaña, introducir el código e iniciar sesión con el administrador aprobado.
5. Esperar a que termine la recolección. El runner crea un ZIP listo para
   compartir junto con los archivos individuales.
6. Descargar el ZIP desde Cloud Shell o copiarlo al destino
   acordado con el cliente.

## Artefactos generados

La corrida produce:

- `Assessment_Report.html`
- `Executive_Summary.html`
- `Stakeholder_Summary.html`
- `Assessment_Data.json`
- `Findings.csv`
- `Assessment_Log.txt`
- `../Fabric_Assessment_<timestamp>.zip`

## Seguridad y alcance

- Las llamadas al tenant son de solo lectura.
- No se solicitan permisos `ReadWrite`.
- El token se usa en memoria y no se persiste entre ejecuciones.
- No se extrae el contenido de los reportes o modelos de negocio; se recopila
  metadata administrativa y métricas disponibles.
- El cliente conserva el control del login, el tenant y los reportes.

## Diagnóstico rápido

| Situación | Acción |
|---|---|
| `run-assessment.ps1` no está firmado | En una máquina local, usar el ZIP versionado, validar su checksum y seguir [`CUSTOMER-WEBAPP.md`](CUSTOMER-WEBAPP.md#si-powershell-exige-una-firma-digital) |
| `AADSTS65002` | Verificar que se usa el Client ID de la app registration propia, no uno de Microsoft |
| `Access denied` | Confirmar rol Fabric/Power BI Administrator y consentimiento administrativo |
| No aparece device code | Reintentar en una nueva sesión de Cloud Shell |
| No se proporcionó archivo de eventos | El assessment continúa con metadata administrativa; para análisis de CU/throttling configurar Eventstream y usar `-CapacityEventsFile` |
| La corrida se interrumpe | Repetir con `-Resume` para usar el checkpoint |
| El preflight falla | Revisar `docs/APP-REGISTRATION.md` y la conectividad saliente |
