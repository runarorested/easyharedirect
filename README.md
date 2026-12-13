<img src="custom_components/redireccion_web/brand/icon@2x.png" alt="" width="96" align="right">

# Easy HA Redirect

A small Home Assistant integration that makes `http://homeassistant.local` (port 80) open the Home Assistant interface, wherever it actually listens (port 8123 by default).

*Versión en español [más abajo](#español).*

## What it does

- If Home Assistant serves its interface on a port other than 80, and port 80 is free on the machine, it starts a tiny web server on port 80 that redirects every request to the same address and path on Home Assistant's port: `http://homeassistant.local/lovelace/0` → `http://homeassistant.local:8123/lovelace/0`.
- It keeps whatever name or IP address you typed, so it keeps working if you rename the host (for example to `haos`).
- It reads the port and whether HTTPS is used from Home Assistant's own settings. There is nothing to configure.
- If port 80 is used by Home Assistant itself or by another app or program, it does nothing and says so.

## Status

- The integration entry's title shows the status, for example *Active: homeassistant.local:80 → homeassistant.local:8123*.
- A **Redirect status** sensor (`active` / `inactive`) has the details as attributes.
- If another app or program holds port 80, a warning appears in **Settings → System → Repairs**, with a **Check now** button.

Nothing runs in a loop. It checks when Home Assistant starts, when an app starts or stops, when the host name or the general settings change, and when you press **Check now**.

## Installation

1. In Home Assistant, add this repository as a custom repository (category *Integration*) and install **Easy HA Redirect**.
2. Restart Home Assistant.
3. **Settings → Devices & services → Add integration → Redirección del puerto 80**. It can only be added once.

Requires Home Assistant 2026.12 or newer.

## Development

```bash
pip install pytest-homeassistant-custom-component
pytest
```

---

## Español

Integración para Home Assistant que hace que `http://homeassistant.local` (puerto 80) abra la interfaz de Home Assistant, esté en el puerto que esté (8123 por defecto).

- Si Home Assistant sirve la interfaz en otro puerto que no sea el 80 y el 80 está libre, crea un pequeño servidor en el puerto 80 que redirige al mismo nombre y ruta en el puerto de Home Assistant.
- Mantiene el nombre o la IP que escribas, así que sigue funcionando si cambias el nombre de la máquina.
- El puerto y si usa HTTPS los lee de la configuración de Home Assistant. No hay nada que configurar.
- Si el puerto 80 está ocupado (por la interfaz de Home Assistant o por otra aplicación o programa), no hace nada y lo indica.

**Estado:** el título de la entrada muestra si está activada; el sensor **Estado de la redirección** da los detalles; y si otro programa ocupa el puerto 80, aparece un aviso en **Ajustes → Sistema → Reparaciones** con el botón **Comprobar ahora**.

**Instalación:** añade este repositorio como repositorio personalizado (tipo *Integración*), instala **Easy HA Redirect**, reinicia Home Assistant y añade la integración desde **Ajustes → Dispositivos y servicios → Añadir integración → Redirección del puerto 80**.
