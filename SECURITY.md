# Política de seguridad

## Credenciales y datos locales

- Las cookies de TikTok y YouTube, los tokens de Telegram, la configuración
  local, los datos de curación y los vídeos **nunca** se versionan. Están
  cubiertos por `.gitignore` y viven en `Credenciales/`, `Data/` y `Videos/`.
- Las cookies se guardan con permisos restringidos (`0600`). No las pegues en
  incidencias, chats, capturas ni logs.
- El login remoto del puerto `8765` usa un token temporal en la URL y caduca a
  los 30 minutos. No compartas esa dirección fuera de tu red local o túnel SSH.
- Antes de subir un log o una captura, comprueba que no aparezcan tokens,
  cookies, rutas privadas ni datos personales.

## Informar de una vulnerabilidad

- No abras una incidencia pública que incluya secretos o datos de una cuenta.
- Usa el canal privado de seguridad del repositorio (GitHub Security
  Advisories, «Report a vulnerability») o contacta con el mantenedor por un
  medio privado.
- Incluye una descripción del problema, pasos para reproducirlo y el impacto
  estimado, usando datos de ejemplo y nunca credenciales reales.
