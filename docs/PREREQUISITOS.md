# Prerrequisitos del assessment portable

## Requisitos del cliente

- Tenant con Microsoft Fabric o Power BI.
- Usuario con rol **Fabric Administrator** o **Power BI Administrator**.
- Consentimiento administrativo para la app registration del assessment.
- Permisos delegados de solo lectura descritos en `PERMISSIONS.md`.
- Acceso a Azure Portal y Azure Cloud Shell.
- Conectividad HTTPS saliente hacia Microsoft Fabric, Power BI, Entra ID, PyPI
  o el feed corporativo aprobado y, cuando se use Eventhouse, el
  `queryServiceUri` Kusto devuelto por Fabric.

## No requerido para una ejecución puntual

El cliente no necesita crear ni pagar recursos adicionales para ejecutar una
corrida puntual:

- No requiere AKS.
- No requiere Azure Container Registry.
- No requiere Azure Key Vault.
- No requiere Storage Account.
- No requiere una máquina virtual.
- No requiere desplegar capacidades, workspaces ni otros recursos Fabric.

## App registration

La aplicación debe ser una app registration propia, preferiblemente
multi-tenant cuando se use con distintos clientes. Debe tener los permisos
delegados de solo lectura indicados en `PERMISSIONS.md` y consentimiento
administrativo en el tenant evaluado.

El operador necesita el **Application (client) ID**. No se debe usar el
Client ID de una aplicación de primera parte de Microsoft.

## Herramientas

### Azure Cloud Shell

Es la opción recomendada. Incluye Python y Git, por lo que no requiere
instalación local.

### Máquina local

Como alternativa, se necesita:

- Python 3.10 o superior.
- Git.
- Acceso a PyPI o a un feed corporativo que contenga `msal>=1.28.0`,
  `requests>=2.31.0`, `jinja2>=3.1.4`, `flask>=3.0.0` y
  `python-dotenv>=1.0.0`.
- Una política de ejecución que permita el runner local, o autorización para
  usar la alternativa directa con Python documentada en
  [`CUSTOMER-WEBAPP.md`](CUSTOMER-WEBAPP.md#si-powershell-exige-una-firma-digital).

Para paquetes descargados, verifica el checksum y ejecuta `Unblock-File` sobre
el ZIP antes de extraerlo. No se recomienda cambiar o evadir políticas
corporativas `AllSigned`.

## Parámetros de ejecución

| Parámetro | Requerido | Descripción |
|---|---:|---|
| `TenantId` | Sí, en modo real | GUID o dominio del tenant que se evaluará |
| `ClientId` | Sí, en modo real | Application ID de la app aprobada |
| `CapacityEventsFile` | No | Archivo JSON/JSONL explícito; tiene prioridad sobre Eventhouse |
| `CapacityEventsLookbackDays` | No | Ventana Eventhouse entre 1 y 30 días; predeterminado 7 |
| `DisableEventhouseAuto` | No | Deshabilita expresamente el autodiscovery de Eventhouse |

Si no se proporciona `CapacityEventsFile`, el assessment descubre
automáticamente KQL Databases accesibles, identifica tablas compatibles y
consulta Capacity Events. No necesita instalar el SDK de Azure Data Explorer:
usa HTTPS mediante la dependencia existente `requests`.

## Prerrequisitos para salud de capacidad mediante Eventhouse

La autodetección no crea ni configura la fuente. Antes de ejecutar:

1. Una cuenta con rol **Capacity Administrator** y rol **Contributor** o
   superior en el workspace debe crear el Eventstream desde Real-Time hub.
2. El Eventstream y la capacidad monitoreada deben estar en la misma región.
3. Deben seleccionarse los eventos
   `Microsoft.Fabric.Capacity.Summary`,
   `Microsoft.Fabric.Capacity.State` y
   `Microsoft.Fabric.CapacityOperationEvents.Operation`.
4. El Eventstream debe enrutar los eventos a una KQL Database persistente en
   Eventhouse y conservarlos durante la ventana que se analizará.
5. La cuenta que ejecuta el assessment necesita al menos rol **Viewer** en el
   workspace/KQL Database.
6. La app registration necesita **Azure Data Explorer > Delegated permissions
   > `user_impersonation`** con consentimiento administrativo.
7. La red debe permitir HTTPS hacia `api.fabric.microsoft.com`,
   `login.microsoftonline.com` y el dominio indicado por `queryServiceUri`,
   normalmente `*.kusto.fabric.microsoft.com`.

Fabric no realiza backfill: solo estarán disponibles los eventos capturados
después de iniciar el Eventstream. Consulta
[`CAPACITY-METRICS.md`](CAPACITY-METRICS.md) para el procedimiento y la
prioridad de fuentes.

## Nivel 2: evaluación técnica incluida

| Parámetro | Requerido | Descripción |
|---|---:|---|
| `PacingMs` | No | Espera en milisegundos entre llamadas a la API; el valor predeterminado es 250 ms. |

No requiere permisos adicionales a los ya listados arriba. Por su mayor
volumen de llamadas, se recomienda ejecutarlo en una ventana de bajo tráfico.
