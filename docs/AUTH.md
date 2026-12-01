# Autenticación

## Requisito de producción: app registration propia

El assessment no usa el Client ID de una aplicación de primera parte de Microsoft.
La combinación con las APIs administrativas de Power BI/Fabric requiere
preautorización del propietario de la API y puede producir `AADSTS65002`.

Registra una aplicación propia en Entra ID:

- **Multi-tenant** si el assessment se usará con varios clientes.
- Habilita **Allow public client flows** para el modo interactivo/device code.
- Agrega permisos delegados `Tenant.Read.All`, `Capacity.Read.All` y
  `Dataset.Read.All` de Power BI
  Service. Para las operaciones Fabric REST, el runner solicita sus scopes
  específicos sobre `api.fabric.microsoft.com`; no existe un recurso separado
  llamado "Fabric API" que deba agregarse manualmente.
- Agrega `user_impersonation` de Azure Data Explorer para consultar las KQL
  Databases de Eventhouse que el usuario puede ver.
- Proporciona su Application (client) ID mediante el parámetro o prompt del
  script, o mediante el formulario de la webapp. No es un secreto.

Para un servicio sin operador, usa una app dedicada para Service Principal,
habilita el uso de Service Principals en el tenant de Fabric/Power BI del cliente
y autorízala mediante un grupo de seguridad. Para las Admin APIs soportadas,
la configuración del tenant y el grupo son la autorización principal; evita
agregar permisos de API que requieran consentimiento administrativo si la
documentación del endpoint no los exige. Usa un certificado administrado por
Key Vault cuando sea posible. Nunca pongas el secreto en argumentos de línea
de comandos ni en el repositorio.

La operación Fabric REST `GET /v1/workspaces/{id}/items` es distinta de la
enumeración administrativa: requiere que el Service Principal tenga rol Viewer
en cada workspace consultado. No se obtiene automáticamente por ser Fabric
Administrator.

## Modo delegado por código de dispositivo

El script usa [MSAL Python](https://github.com/AzureAD/microsoft-authentication-library-for-python)
con el Public Client de la app registration propia.

Flujo:

1. El operador proporciona Tenant ID y Client ID en el script o la webapp.
2. El runner muestra un código de un solo uso y abre la página de verificación
   en el navegador.
3. El administrador de Fabric/Power BI del cliente inicia sesión con las
   políticas de MFA y Conditional Access de su organización.
4. El token se solicita **únicamente** con los scopes de solo lectura necesarios (ver
   `docs/PERMISSIONS.md`).
5. El token vive en memoria durante la ejecución del proceso. No se escribe a disco, no
   se cachea entre ejecuciones, no se registra ninguna credencial persistente.
6. Al terminar el proceso, no queda ningún artefacto de autenticación en el tenant del
   cliente.

En un entorno headless, el intento de apertura no bloquea el proceso y el enlace
permanece visible en la consola para autenticar desde otro dispositivo. Después
del login de Power BI, el runner intenta obtener
silenciosamente el token de Fabric con la misma cuenta y el caché MSAL en memoria.
Normalmente el operador introduce un solo código; si el tenant requiere interacción o
consentimiento adicional para Fabric, el runner muestra un segundo código como fallback
y vuelve a abrir la página de verificación. Si se descubre un Eventhouse, el
runner intenta obtener silenciosamente un token para Azure Data Explorer y
muestra otro código solamente cuando el tenant exige interacción o
consentimiento adicional.

## Modo avanzado por certificado

El único modo alternativo expuesto por el CLI interno es
`service-principal-certificate`, reservado para automatización administrada y
no disponible en la webapp ni en el runner PowerShell:

```powershell
$env:FABRIC_ASSESSMENT_CLIENT_ID = "<APPLICATION-ID>"
$env:FABRIC_ASSESSMENT_TENANT_ID = "<CUSTOMER-TENANT-ID>"
$env:FABRIC_ASSESSMENT_CERTIFICATE_PATH = "C:\Secure\fabric-assessment-private-key.pem"
$env:FABRIC_ASSESSMENT_CERTIFICATE_THUMBPRINT = "<CERTIFICATE-THUMBPRINT>"

.\.venv\Scripts\python.exe -m fabric_assessment --auth service-principal-certificate
```

El certificado público correspondiente debe estar registrado en la App
Registration. El archivo PEM debe contener la clave privada y permanecer en
una ruta protegida del equipo del cliente.

En el tenant del cliente, un administrador debe habilitar el uso de
Service Principals para las Admin APIs de Power BI/Fabric y autorizar la
aplicación mediante el grupo de seguridad definido por la política del tenant.
Este modo debe validarse contra todas las fuentes requeridas antes de adoptarlo
para ejecuciones de producción.

## Elección del modo en producción

El login delegado mediante `device-code` es el único modo disponible en el
script portable y la webapp. Tenant ID y Client ID se proporcionan al iniciar
cada ejecución; no se necesita `.env.local` ni Client Secret. La autenticación
por certificado queda reservada para automatización avanzada mediante el CLI
interno.
