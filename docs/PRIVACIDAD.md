# Privacidad y manejo de resultados

Los reportes pueden contener información administrativa del tenant, como
nombres de capacidades, workspaces, dominios, usuarios administradores,
configuraciones y hallazgos de gobierno.

## Reglas de manejo

- Tratar los resultados como información confidencial del cliente.
- Guardar la carpeta `out/` solo en ubicaciones aprobadas por el cliente.
- Compartir preferiblemente el ZIP generado por el runner usando el repositorio
  documental autorizado.
- No subir reportes a repositorios Git ni a servicios personales.
- No incluir tokens, secretos ni archivos de autenticación en el paquete.
- Eliminar copias temporales de Cloud Shell después de confirmar la entrega.

## Alcance de los datos

El assessment recopila metadata administrativa y métricas disponibles. No
descarga el contenido de reportes, modelos semánticos, notebooks o datos de
negocio.

La autenticación usa un token temporal en memoria. El token no se incluye en
los logs ni en los reportes.
# Retención y distribución para pilotos

- Los reportes contienen nombres, identificadores, administradores y
  configuración operativa del tenant, aunque no contienen datos de negocio.
- Guardar la carpeta de salida únicamente en una ubicación aprobada por el
  cliente y evitar sincronización externa no autorizada.
- No adjuntar `Assessment_Data.json`, `Findings.csv` o
  `Run_Diagnostics.json` a tickets o correos sin autorización.
- Aplicar la política de retención del cliente y eliminar checkpoints, ZIP y
  copias temporales al finalizar el engagement.
- Nunca compartir tokens, códigos de dispositivo ni logs de autenticación.
# Naturaleza de la herramienta

Fabric Tenant Assessment Portable fue desarrollado de forma independiente por
un Solution Engineer para apoyar evaluaciones técnicas. No es un producto,
servicio, certificación ni assessment oficial de Microsoft y no sustituye
revisiones o soporte oficiales.

La aplicación no incorpora telemetría propia ni envía metadatos o resultados al
autor o a un servicio externo de recolección. La autenticación y las consultas
se realizan contra los servicios Microsoft configurados para el tenant. Los
resultados se guardan en la carpeta local elegida por el operador y permanecen
bajo custodia del cliente u operador.
