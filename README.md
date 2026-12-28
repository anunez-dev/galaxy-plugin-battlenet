![Battle.net para GOG Galaxy](.github/banner.svg)

<div align="center">

Tu biblioteca de Battle.net en GOG Galaxy 2.1 o posterior.

[![Descargar la última versión](https://img.shields.io/github/v/release/anunez-dev/galaxy-plugin-battlenet?style=for-the-badge&label=Descargar&color=148eff)](https://github.com/anunez-dev/galaxy-plugin-battlenet/releases/latest)

![Windows](https://img.shields.io/badge/Windows-64%20bits-444?style=flat-square) [![Licencia MIT](https://img.shields.io/badge/licencia-MIT-444?style=flat-square)](LICENSE)

</div>

## Qué hace

- Muestra tus juegos comprados y los gratuitos compatibles.
- Detecta los juegos instalados y cuál está abierto.
- Instala, abre y desinstala a través de Battle.net.
- Cuenta el tiempo de juego en tu equipo.

## Qué mejora

Versión no oficial, basada en la [2.1.22 de melcom](https://github.com/melcom-creations/galaxy-integration-battlenet):

- Inicias sesión en la página de Blizzard, sin crear un cliente de API.
- Ya no aparecen como gratuitos juegos que no tienes.
- Sin conexión, conserva la última lista de juegos.
- Los instalados se detectan aunque falte algún ajuste de Battle.net.

La lista completa está en [CHANGELOG.md](CHANGELOG.md).

## Instalar

1. Cierra GOG Galaxy, también en la bandeja del sistema.
2. Descarga el ZIP y extráelo entero.
3. Abre `Instalar.cmd`. La versión anterior se guarda en Documentos.
4. Abre Battle.net y después GOG Galaxy, conecta la integración y sincroniza.

<details>
<summary>Instalar a mano</summary>

En lugar del paso 3, copia la carpeta del plugin que hay en el ZIP a esta ruta, sustituyendo la anterior:

```text
%localappdata%\GOG.com\Galaxy\plugins\installed\battlenet_ba170431-0649-482f-863b-d248592f1842
```

No dejes copias dentro de `installed`: Galaxy carga todas las carpetas que encuentra.

</details>

## Bueno saberlo

- **Sesión:** al entrar, marca la casilla para mantenerla iniciada. Si Blizzard vuelve a pedir la contraseña, desconecta y conecta la integración para ver las compras nuevas.
- **Juegos que faltan:** Overwatch y algunas ediciones de World of Warcraft solo aparecen después de instalarlas.
- **WoW Classic:** sus ediciones comparten una ficha. Jugar abre Battle.net, y allí eliges la edición.
- **Warcraft III clásico:** aparece como no instalado, porque comparte registro con Reforged. Al pulsar Instalar se abre una guía.
- **China:** las cuentas de esa región no son compatibles.


## Si algo falla

Reinicia Battle.net y GOG Galaxy, y sincroniza una vez. Si no se arregla, [abre una incidencia](https://github.com/anunez-dev/galaxy-plugin-battlenet/issues) y cuenta qué pasos seguiste. El registro del plugin puede contener datos de tu cuenta, así que revísalo antes de compartirlo:

```text
%programdata%\GOG.com\Galaxy\logs\plugin-battlenet-ba170431-0649-482f-863b-d248592f1842.log
```

## Créditos

Integración original: [Friends of Galaxy, bartok765 y colaboradores](https://github.com/FriendsOfGalaxy/galaxy-integration-blizzard). Adaptación a 64 bits y mantenimiento: [melcom](https://github.com/melcom-creations), a quien puedes [invitar a un café](https://paypal.me/melcom2630).

Proyecto sin relación con GOG ni con Blizzard. Licencia [MIT](LICENSE).
