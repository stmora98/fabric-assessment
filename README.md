# Fabric Tenant Assessment Portable

## v2.0.0-rc.6

Release Candidate enfocada en operación local y mantenimiento de resultados:

- Nuevo `scripts\run-webapp.ps1` que crea o actualiza el entorno aislado,
  instala el código del release actual y evita iniciar versiones antiguas
  presentes en el Python global.
- Eliminación selectiva de múltiples corridas desde la webapp, con
  confirmación, borrado de reportes asociados y validación de rutas.
- Los workspaces administrativos de tipo `AdminWorkspace` se clasifican como
  no aplicables para inventario de items y ya no reducen incorrectamente la
  cobertura.
- Bloqueo de limpieza del historial mientras existe un assessment activo.
- Documentación y pruebas de regresión actualizadas.

## v2.0.0-rc.5

Release Candidate enfocada en transparencia para clientes y prácticas de
Application Lifecycle Management (ALM):

- Aviso visible y consistente de herramienta independiente, no oficial de
  Microsoft, en webapp y reportes.
- Declaración explícita de operación read-only, ejecución local, ausencia de
  telemetría propia y custodia de resultados por el cliente u operador.
- Nueva sección **ALM y control de cambios** con cobertura Git por workspace,
  proveedor GitHub/Azure DevOps, repositorio, rama y deployment pipelines.
- Diferenciación entre ausencia de adopción y fuentes no evaluables para evitar
  conclusiones negativas cuando una API no está disponible.
- Roadmap de evolución hacia una matriz de Go-Live Readiness y un assessment
  centrado en workloads críticos.

## v2.0.0-rc.4

Release Candidate con integración automática de Capacity Events mediante
Eventhouse:

- Autodiscovery de KQL Databases accesibles y selección de la fuente compatible.
- Autenticación delegada adicional para Azure Data Explorer solo cuando existe
  una candidata de Eventhouse.
- Consulta read-only de eventos Summary, State y Operation con ventana de 1 a
  30 días y fallback explícito a Capacity Metrics experimental.
- Nueva sección de salud de capacidad con tendencia de CU, throttling, fallos,
  sobrecarga y consumo por workload u operación.
- Selector offline Top 10, Top 25, Top 50 o Todos para el consumo observado.
- Recomendaciones de configuración diferenciadas según estado y límite de
  memoria del workload.
- Documentación de instalación, red, app registration, permisos y preparación
  de Capacity Events actualizada para clientes.

## v2.0.0-rc.3

Release Candidate con documentación corregida para la distribución de la
webapp:

- Guía completa de instalación y ejecución local para clientes.
- `Dataset.Read.All` documentado de forma consistente con el código.
- Separación clara entre permisos Power BI configurados en la app registration
  y scopes Fabric solicitados durante el login.

## v2.0.0-rc.2

Release Candidate para el primer piloto guiado con cliente:

- Progreso visible por etapas y detalles técnicos colapsables.
- Pantalla final sin `iframe`, con score, cobertura, confianza y prioridades.
- Acciones claras para reportes y descargas de datos o diagnóstico.
- Opciones avanzadas separadas del flujo principal.
- Fechas legibles y prioridades antes de la metodología en los reportes.
- Autenticación delegada mediante Tenant ID, Client ID y código de dispositivo.
- Preflight de identificadores, escritura local, conectividad y checkpoints.
- Health Score ponderado por controles con cobertura y confianza separadas.
- Aviso explícito de tratamiento local de metadatos.
- Versión visible en webapp, CLI, reportes y archivos JSON.
- Diagnóstico exportable en `Run_Diagnostics.json`.
- Validación limpia del paquete y checksums SHA-256.
- Validación real con 8/8 fuentes, cobertura 100% y Capacity Metrics experimental.

Consulta `docs/CUSTOMER-PILOT.md` antes de ejecutar el assessment con un cliente.
Si actualizas desde `portable-v1.8.1`, consulta `docs/MIGRATING-V2.md`.

## v1.8.1

Esta versión corrige la limpieza del checkpoint en Windows/OneDrive: los bloqueos
transitorios se reintentan y un archivo que continúe bloqueado genera un warning
sin convertir un assessment ya completado en un fallo.

Esta versión incorpora Capacity Events como fuente opcional para tendencias de
CU y throttling, readiness arquitectónico con evidencia y siguientes pasos, y
mejoras de navegación responsive en los reportes. El historial del webapp se
ordena por fecha real de ejecución. Se mantienen los límites explícitos de
cobertura: las métricas Capacity Events requieren datos proporcionados por el
operador y los criterios que dependen de políticas del cliente se muestran como
no evaluables hasta contar con ese contexto.

Distribución portable del assessment de Microsoft Fabric para ejecutar bajo
demanda desde Azure Cloud Shell o desde una máquina local.

El assessment es **read-only**: consulta metadata administrativa de Fabric/Power
BI, evalúa capacidad, workspaces, seguridad, conectividad y gobierno, y genera
un paquete de reportes. No crea, modifica ni elimina recursos del cliente.

Fabric Tenant Assessment Portable es una herramienta independiente desarrollada
por un Solution Engineer para apoyar evaluaciones técnicas. No es un producto,
servicio, certificación ni assessment oficial de Microsoft. Se ejecuta
localmente, no incorpora telemetría propia y no envía metadatos o resultados al
autor ni a un servicio externo de recolección.

## Ejecución recomendada: Azure Cloud Shell

En Azure Portal, abre **Cloud Shell > PowerShell** y ejecuta:

```powershell
git clone --branch main --single-branch --depth 1 `
  https://github.com/cesaru_microsoft/fabric-tenant-assessment-portable.git `
  fabric-tenant-assessment-portable
Set-Location fabric-tenant-assessment-portable

.\scripts\run-assessment.ps1 `
  -TenantId "<CUSTOMER_TENANT_ID>" `
  -ClientId "<APP_CLIENT_ID>"
```

El runner crea un entorno Python aislado, instala únicamente las dependencias
necesarias, inicia autenticación por device code y deja los resultados en `out/`.
El `Assessment_Report.html` incluye navegación lateral por vistas: resumen,
plan de acción, todos los hallazgos y cada pilar individual.

Para validar la distribución sin conectarse a Fabric:

```powershell
.\scripts\run-assessment.ps1 -Demo
```

## Interfaz web local

La webapp usa el mismo flujo delegado `device-code` que el script y no requiere
`.env.local` ni Client Secret. Iníciala con el runner para asegurar que se use
el entorno aislado y la versión incluida en esta carpeta:

```powershell
.\scripts\run-webapp.ps1
```

Abre `http://127.0.0.1:5678`, introduce el Tenant ID y el Application (client)
ID de la app aprobada, e inicia el assessment. Ambos identificadores se mantienen
en memoria durante la ejecución y no se guardan en los reportes. Opcionalmente,
`--client-id` permite precargar el Client ID en el formulario.

Para preparar una ejecución desde el ZIP publicado y completar el flujo desde
una instalación limpia, consulta
[`docs/CUSTOMER-WEBAPP.md`](docs/CUSTOMER-WEBAPP.md).

Sin un archivo de Capacity Events, el assessment descubre automáticamente
Eventhouse/KQL Databases accesibles y consulta los eventos oficiales de los
últimos 7 días. Si no encuentra una fuente compatible, conserva el diagnóstico
y usa como fallback la consulta experimental al semantic model activo de
Microsoft Fabric Capacity Metrics. Ese fallback se etiqueta como no soportado
para consumo externo y no afecta el Health Score.

## Nivel 2: evaluación técnica incluida

Además del Nivel 1 (postura e inventario del tenant), el assessment puede
ejecutar la pasada técnica estándar sobre la salud de refrescos de datasets
y dataflows. Se activa en el mismo comando:

```powershell
.\scripts\run-assessment.ps1 `
  -TenantId "<CUSTOMER_TENANT_ID>" `
  -ClientId "<APP_CLIENT_ID>" `
  # El Nivel 2 se ejecuta automáticamente
```

Es una pasada más pesada; se recomienda ejecutarla en una ventana de bajo
tráfico. Ver [`docs/TECHNICAL-ASSESSMENT.md`](docs/TECHNICAL-ASSESSMENT.md)
para el detalle, permisos y pacing recomendado.

## Requisitos del cliente

- Tenant con Microsoft Fabric o Power BI.
- Usuario con rol Fabric Administrator o Power BI Administrator.
- Consentimiento administrativo para la app registration propia.
- Scopes delegados read-only documentados en `docs/PERMISSIONS.md`.
- Acceso a Azure Portal y Cloud Shell.
- Para salud de capacidad, Capacity Events persistidos en Eventhouse y rol
  Viewer sobre el workspace/KQL Database que los contiene.

No se requiere AKS, ACR, Key Vault, Storage Account ni una VM para una
ejecución puntual.

## Entregables

Cada ejecución crea `out/<timestamp>/` con:

- `Executive_Summary.html`
- `Stakeholder_Summary.html`
- `Assessment_Report.html`
- `Assessment_Data.json`
- `Findings.csv`
- `Capacity_Workloads.csv`
- `Assessment_Log.txt`

Consulta `docs/CUSTOMER-RUNBOOK.md` para el procedimiento completo.

Documentación adicional:

- [`docs/PREREQUISITOS.md`](docs/PREREQUISITOS.md): requisitos funcionales y
  parámetros de ejecución.
- [`docs/CUSTOMER-WEBAPP.md`](docs/CUSTOMER-WEBAPP.md): prerrequisitos e
  instrucciones exactas para ejecutar la interfaz web local.
- [`docs/APP-REGISTRATION.md`](docs/APP-REGISTRATION.md): checklist para aprobar
  la aplicación en Entra ID.
- [`docs/CAPACITY-METRICS.md`](docs/CAPACITY-METRICS.md): cómo configurar el
  origen de Capacity Events, autodiscovery de Eventhouse y fallback de Fabric
  Capacity Metrics.
- [`docs/MODULES.md`](docs/MODULES.md): qué evalúa cada pilar y qué hace cada
  módulo de soporte.
- [`docs/TECHNICAL-ASSESSMENT.md`](docs/TECHNICAL-ASSESSMENT.md): Nivel 2
  incluido de salud técnica de refrescos, permisos y pacing recomendado.
- [`docs/AUTH.md`](docs/AUTH.md): autenticación y app registration.
- [`docs/PERMISSIONS.md`](docs/PERMISSIONS.md): permisos exactos.
- [`docs/PRIVACIDAD.md`](docs/PRIVACIDAD.md): manejo seguro de reportes y datos.
- [`docs/ROADMAP.md`](docs/ROADMAP.md): evolución acordada hacia Go-Live
  Readiness, higiene basada en actividad y assessment por workload.
