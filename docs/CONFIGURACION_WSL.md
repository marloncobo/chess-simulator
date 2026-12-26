# Windows con WSL como entorno opcional

Quienes trabajan directamente en Ubuntu pueden seguir la [guía de Ubuntu nativo](INSTALACION_UBUNTU.md). Para trabajar desde Windows se necesita Ubuntu 22.04 en WSL 2 con WSLg para las ventanas gráficas.

## Preparar Ubuntu

En PowerShell, comprobar el nombre de la distribución y abrirla.

```powershell
wsl --list --verbose
wsl -d Ubuntu-22.04
```

Instalar las dependencias y compilar Kortex **dentro de Ubuntu** siguiendo los apartados 1 a 3 de la [guía de instalación](INSTALACION_UBUNTU.md). Usar el intérprete y el ejecutable de Stockfish de Linux. El entorno virtual de Windows se mantiene separado.

## Elegir dónde trabajar

- **Clon Linux.** Clonar en Ubuntu y ejecutar desde la raíz del clon. Es posible editarlo desde un editor conectado a WSL.
- **Clon Windows.** Abrir su carpeta en una terminal WSL mediante la ruta montada bajo `/mnt/c/`. También se puede usar el lanzador de PowerShell desde el clon de Windows.
- **Copia sincronizada existente.** Si ya se configuró una copia unidireccional, editar en el origen y ejecutar en el destino. Consultar las notas de la máquina antes de modificar esa copia.

Desde Ubuntu, con el espacio de trabajo en `~/ros2_ws` o indicado por `KINOVA_WS`:

```bash
bash brazo_kinova/simular_brazo.sh --stockfish /usr/games/stockfish
```

Como alternativa desde PowerShell, sustituir la ruta de ejemplo por la ruta absoluta de Kortex en Linux. El lanzador de Windows usa `Ubuntu-22.04` salvo que se defina `KINOVA_WSL_DISTRO`.

```powershell
.\brazo_kinova\simular_brazo_wsl.cmd --workspace /home/tu_usuario/ros2_ws --stockfish /usr/games/stockfish
```

Usar una sola sesión por dominio ROS. La [guía del modo manual](KINOVA_SIMULACION_WSL.md) amplía las opciones de escena, RViz y control de piezas.

## Configuración privada

Guardar rutas absolutas, nombres de distribución, dominios elegidos y detalles de automatización en `CONTEXTO_LOCAL.md` en la raíz del clon. Git ignora ese archivo. Compartir los cambios del equipo mediante Git. Cada colaborador administra sus dependencias de forma independiente.
