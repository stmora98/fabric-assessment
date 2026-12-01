# Guía para clientes: Fabric Tenant Assessment Webapp

## Alcance

Fabric Tenant Assessment realiza una evaluación de solo lectura sobre metadatos
administrativos de Microsoft Fabric y Power BI. No crea, modifica ni elimina
recursos del tenant y no consulta contenido de negocio de reportes o modelos.

La webapp se ejecuta en el equipo del operador y escucha únicamente en
`http://127.0.0.1:5678`. Los resultados quedan en la carpeta local `out`.

## Prerrequisitos

### Tenant y usuario

- Tenant con Microsoft Fabric o Power BI.
- Cuenta con rol **Fabric Administrator** o **Power BI Administrator**.
- Autorización para almacenar localmente los metadatos y resultados.
- Políticas de Conditional Access compatibles con el flujo de código de
  dispositivo.

### App registration

Usa una app registration propia del operador o del cliente. No uses el Client
ID de una aplicación de primera parte de Microsoft.

1. Selecciona **Accounts in any organizational directory** si se usará con
   distintos clientes.
2. En **Authentication**, habilita **Allow public client flows**.
3. En **API permissions**, agrega estos permisos delegados de **Power BI
   Service**:
   - `Tenant.Read.All`
   - `Capacity.Read.All`
   - `Dataset.Read.All`
4. Agrega **Azure Data Explorer > Delegated permissions >
   `user_impersonation`** para la consulta automática de Eventhouse. Si no
   aparece inicialmente, usa **APIs my organization uses** y busca
   **Azure Data Explorer**.
5. Concede **Grant admin consent** en el tenant evaluado.
6. Guarda el **Directory (tenant) ID** y el **Application (client) ID**.

El runner solicita durante el login los scopes Fabric REST `Tenant.Read.All` y
`Workspace.Read.All` para `https://api.fabric.microsoft.com`. No agregues un
recurso independiente llamado "Fabric API" en **API permissions**.

No se necesita Client Secret.

### Equipo local

- Windows con PowerShell.
- Python 3.10 o superior disponible como `python`.
- Acceso a PyPI o a un feed corporativo aprobado que contenga `msal`,
  `requests`, `jinja2`, `flask` y `python-dotenv`.
- Conectividad HTTPS saliente hacia:
  - `login.microsoftonline.com`
  - `api.powerbi.com`
  - `api.fabric.microsoft.com`
  - El `queryServiceUri` HTTPS del Eventhouse, normalmente bajo
    `*.kusto.fabric.microsoft.com`.
  - PyPI, para instalar las dependencias de Python.
- Carpeta local con permisos de escritura. Se recomienda evitar OneDrive para
  reducir bloqueos transitorios.

No se requiere AKS, ACR, Key Vault, Storage Account, una VM ni otros recursos
de Azure.

### Fuente Eventhouse para salud de capacidad

El assessment detecta y consulta la fuente, pero no crea el Eventstream ni el
Eventhouse. Antes de la corrida:

1. Un Capacity Administrator, con Contributor o superior en el workspace, crea
   en Real-Time hub los orígenes **Capacity overview events** y **Capacity
   operation events**.
2. La capacidad, el Eventstream y su destino deben permanecer en la misma
   región.
3. El Eventstream envía Summary, State y Operation a una KQL Database
   persistente.
4. La cuenta que ejecuta el assessment tiene al menos Viewer en el workspace y
   lectura sobre la KQL Database.
5. La tabla contiene eventos dentro de la ventana seleccionada. Fabric no
   reconstruye eventos anteriores a la creación del Eventstream.

La configuración detallada se encuentra en
[`CAPACITY-METRICS.md`](CAPACITY-METRICS.md).

## Archivos de distribución

Entrega por un canal aprobado:

- El ZIP portable de la versión acordada.
- El archivo `SHA256SUMS.txt` del mismo release.

Verifica el ZIP antes de extraerlo:

```powershell
Get-FileHash .\fabric-tenant-assessment-portable-<version>.zip -Algorithm SHA256
Get-Content .\SHA256SUMS.txt
```

No continúes si ambos valores no coinciden.

Después de verificar el checksum, elimina la marca de archivo descargado de
Internet antes de extraerlo:

```powershell
Unblock-File .\fabric-tenant-assessment-portable-<version>.zip
```

## Instalación y prueba

Extrae el paquete y entra en la carpeta creada:

```powershell
Expand-Archive `
  .\fabric-tenant-assessment-portable-<version>.zip `
  -DestinationPath .\fabric-assessment

Set-Location `
  .\fabric-assessment\fabric-tenant-assessment-portable-<version>
```

Confirma la versión de Python:

```powershell
python --version
```

Prepara el entorno aislado y ejecuta la prueba sin conectarte al tenant:

```powershell
.\scripts\run-assessment.ps1 -Demo
```

El comando crea `.venv`, instala las dependencias y genera resultados de
muestra en `out`. La prueba es correcta cuando termina con
`Assessment completado`.

### Si PowerShell exige una firma digital

Un error como `run-assessment.ps1 is not digitally signed` indica una política
de ejecución de Windows, no un fallo del assessment.

Primero confirma que usas el ZIP portable del release. Una carpeta llamada
`fabric-tenant-assessment-portable-main` normalmente proviene de
**Code > Download ZIP** y no es el paquete de cliente versionado.

Consulta las políticas efectivas:

```powershell
Get-ExecutionPolicy -List
```

- Con `RemoteSigned`, verificar el checksum y ejecutar `Unblock-File` sobre el
  ZIP antes de extraerlo normalmente resuelve el bloqueo.
- Si el paquete ya fue extraído después de verificar su checksum, desbloquea
  únicamente el runner:

  ```powershell
  Unblock-File .\scripts\run-assessment.ps1
  ```

- Con `AllSigned` en `MachinePolicy` o `UserPolicy`, la política está
  administrada por la organización. No la cambies ni la omitas sin aprobación
  de TI. Solicita un script firmado o usa la alternativa directa con Python:

  ```powershell
  python -m venv .venv
  .\.venv\Scripts\python.exe -m pip install --upgrade pip
  .\.venv\Scripts\python.exe -m pip install -e .
  .\.venv\Scripts\python.exe -m fabric_assessment --demo --output-dir out
  .\.venv\Scripts\python.exe -m fabric_assessment.webapp
  ```

Esta alternativa no modifica la política de ejecución y no requiere activar el
entorno virtual.

## Iniciar la webapp

Desde la misma carpeta:

```powershell
.\scripts\run-webapp.ps1
```

El runner crea o actualiza `.venv`, instala el código de la carpeta actual y
muestra la versión antes de iniciar. Esto evita usar por accidente una versión
antigua instalada en el Python global.

Mantén esa ventana de PowerShell abierta y visita:

```text
http://127.0.0.1:5678
```

No inicies la webapp con `--host 0.0.0.0` ni expongas el puerto en la red. La
interfaz está diseñada para uso local.

## Ejecutar el assessment

1. En **Modo**, selecciona **Tenant real (login delegado)**.
2. Introduce el Tenant ID del tenant que se evaluará.
3. Introduce el Application (client) ID de la app aprobada.
4. Deja marcado **Descubrir y consultar automáticamente Eventhouse/KQL**.
5. Conserva 7 días como ventana inicial. El rango permitido es 1 a 30 días.
6. Deja vacío el archivo de eventos de capacidad salvo que hayas recibido un
   JSON o JSONL válido; un archivo explícito tiene prioridad.
7. No selecciones **Reanudar** en la primera ejecución.
8. Lee y acepta el aviso de tratamiento local de metadatos.
9. Selecciona **Iniciar assessment**.
10. Espera a que finalice el preflight.
11. Cuando aparezca el código de dispositivo, abre el enlace mostrado, introduce
   el código e inicia sesión con la cuenta administrativa aprobada.
12. Completa MFA y los consentimientos requeridos.
13. Si aparece otro código para Microsoft Fabric o Eventhouse/KQL, repite la
    autenticación.
14. Mantén abiertas la página y la consola hasta ver
    **Assessment completado**.

El Nivel 2 de salud técnica se incluye automáticamente. Se recomienda ejecutar
en una ventana de bajo tráfico.

## Resultados

La página final permite abrir o descargar:

- `Executive_Summary.html`
- `Stakeholder_Summary.html`
- `Assessment_Report.html`
- `Assessment_Data.json`
- `Findings.csv`
- `Capacity_Workloads.csv`
- `Run_Diagnostics.json`

Los archivos también quedan en `out\<fecha_y_hora>\`. Pueden contener nombres,
identificadores, administradores y configuración del tenant. Trátalos según la
política de clasificación y retención del cliente.

## Cerrar la webapp

Vuelve a PowerShell y presiona `Ctrl+C`. Aplica después la política acordada de
custodia, transferencia y eliminación de la carpeta `out`.

## Eliminar corridas anteriores

En **Resultados anteriores**, selecciona una o varias corridas y pulsa
**Eliminar seleccionadas**. La webapp solicita confirmación y elimina del
historial las carpetas completas de esas corridas, incluidos sus reportes,
archivos JSON, CSV y diagnóstico. La acción no puede deshacerse y permanece
bloqueada mientras hay un assessment en ejecución.

## Diagnóstico rápido

| Situación | Acción |
|---|---|
| `python` no se reconoce | Instala Python 3.10 o superior y agrégalo a `PATH` |
| `run-assessment.ps1` no está firmado | Verifica que usas el ZIP versionado, valida su checksum y sigue la sección **Si PowerShell exige una firma digital** |
| Falla la instalación | Valida el acceso HTTPS a PyPI y la configuración de proxy |
| No aparece el código | Revisa el detalle técnico y confirma que Conditional Access permite device code |
| `AADSTS65002` | Confirma que se usa una app registration propia |
| Falta consentimiento | Verifica los tres permisos delegados de Power BI y `user_impersonation` de Azure Data Explorer; ejecuta **Grant admin consent** |
| `Access denied` | Confirma el rol administrativo y el tenant usado al iniciar sesión |
| No se descubre Eventhouse | Confirma rol Viewer en el workspace, una KQL Database activa y eventos dentro de la ventana elegida |
| Falla la autorización KQL | Confirma `user_impersonation` de Azure Data Explorer y el consentimiento administrativo |
| El puerto 5678 está ocupado | Inicia con `--port 5680` y abre `http://127.0.0.1:5680` |
| La corrida se interrumpió | Vuelve al inicio y selecciona **Reanudar** |
| OneDrive bloquea archivos | Mueve el paquete a una carpeta local no sincronizada |
