# Instrucciones para IA (Claude, Codex, Cursor, Gemini, Copilot u otra)

Este repo es **APIServiceARCA**, un sistema de CoreX. Las decisiones, preferencias y pendientes de Franco **no están acá**: están en la memoria del proyecto, en la carpeta `memoria/` del repo privado [FrancoMacarioSanchez/CoreXit](https://github.com/FrancoMacarioSanchez/CoreXit/tree/main/memoria).

## Antes de cualquier análisis o cambio
1. `git pull` de CoreXit (main) y de este repo. Si no tenés acceso a CoreXit, pedíselo a Franco antes de decidir nada.
2. En CoreXit leé `memoria/LEEME.md` (cómo leer y escribir la memoria), `memoria/corex/preferencias.md` (reglas de trabajo) y el archivo que toque en `memoria/MEMORY.md`.
3. Leé la documentación de este repo: [README.md](README.md).

## Mientras trabajás
- Español rioplatense en textos, commits e interfaz.
- Si Franco decide algo nuevo o cambia algo abierto (rama, PR, pendiente), actualizá `memoria/` en CoreXit como dice `memoria/LEEME.md`.
- Nunca escribas tokens, contraseñas, claves ni valores de .env en ningún archivo.
- Al terminar, dejá un resumen estructural en `docs/SESION-<tema>.md` de este repo (qué se hizo, decisiones, qué falta) y apuntalo en `memoria/en-curso.md` de CoreXit.



## Ramas y merges (regla de Franco, 2026-12-08)
- No se crea un PR por hilo. Todos los cambios de Claude van a la rama única `Claude` del repo, no a `main` directo.
- Los desarrolladores (Franco y su equipo) aprueban o no el merge de `Claude` a `main`.
- Si la rama `Claude` no existe, crearla desde `main` y subirla con `git push -u origin Claude`. Si ya tiene commits de otro hilo, sumar encima. Nunca force-push.
- Las memorias en `memoria/` de CoreXit siguen su propia regla (push directo a main, ver `memoria/LEEME.md`).
