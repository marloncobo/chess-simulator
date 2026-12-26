# Simulación en Ubuntu 22.04 nativo

Esta es la configuración de referencia para el equipo. Permite jugar una partida con Stockfish, ROS 2 Humble, MoveIt 2 y RViz en una sesión gráfica. Usa hardware ficticio y funciona sin cámaras. Las herramientas de visión tienen dependencias adicionales.

## 1. Preparar el sistema

Si aún no está instalado ROS 2 Humble, seguir la [instalación de Humble para Ubuntu](https://docs.ros.org/en/humble/Installation/Ubuntu-Install-Debs.html) y elegir la distribución de escritorio. Con los repositorios de ROS configurados, abrir Bash y ejecutar:

```bash
sudo apt update
sudo apt install git python3-pip python3-tk stockfish ros-humble-moveit \
  ros-humble-rviz2 python3-rosdep python3-vcstool python3-colcon-common-extensions
python3 -m pip install --user python-chess==1.999
source /opt/ros/humble/setup.bash
```

Usar el Python de Ubuntu compatible con ROS. Si ya hay un entorno de Kortex compilado para Humble, definir `KINOVA_WS` con su ruta y pasar al apartado 3.

## 2. Compilar Kortex una vez

Usar un espacio de trabajo nuevo, separado del clon de Chess Simulator. El ejemplo sigue la [rama Humble de Kortex](https://github.com/Kinovarobotics/ros2_kortex/tree/humble). Si el equipo utiliza otra ruta, ajustar `KINOVA_WS` antes de ejecutar estos comandos.

```bash
export KINOVA_WS="${KINOVA_WS:-$HOME/ros2_ws}"
mkdir -p "$KINOVA_WS/src"
cd "$KINOVA_WS"
git clone --branch humble --single-branch https://github.com/Kinovarobotics/ros2_kortex.git src/ros2_kortex
vcs import src --skip-existing --input src/ros2_kortex/ros2_kortex.humble.repos
vcs import src --skip-existing --input src/ros2_kortex/ros2_kortex-not-released.humble.repos
if [ ! -f /etc/ros/rosdep/sources.list.d/20-default.list ]; then sudo rosdep init; fi
rosdep update
rosdep install --ignore-src --from-paths src -y
colcon build --cmake-args -DCMAKE_BUILD_TYPE=Release
```

## 3. Comprobar el entorno

En una terminal nueva, volver a exportar `KINOVA_WS` si se eligió una ruta diferente de `~/ros2_ws`. Cada equipo conserva su configuración local.

```bash
source /opt/ros/humble/setup.bash
source "${KINOVA_WS:-$HOME/ros2_ws}/install/setup.bash"
ros2 pkg prefix kortex_bringup
ros2 pkg prefix kinova_gen3_lite_moveit_config
ros2 pkg prefix moveit_ros_move_group
python3 -c 'import chess.engine, tkinter, rclpy, moveit_msgs'
test -x /usr/games/stockfish && echo "Stockfish disponible"
```

Los tres paquetes deben devolver sus rutas y Python debe terminar sin errores. Si falta un paquete de Kortex, revisar la compilación y la ruta de `install/setup.bash`.

## 4. Clonar y ejecutar

Si ya se dispone de un clon, abrir su raíz y omitir los comandos de clonación. Usar la rama del equipo que contiene la integración con Stockfish.

```bash
cd "$HOME"
git clone https://github.com/marloncobo/chess-simulator.git
cd chess-simulator
```

Reservar un dominio ROS local para la simulación. El lanzador usa el 73 por defecto. Si está ocupado, elegir otro con `export ROS_DOMAIN_ID`. Desde el clon:

```bash
bash brazo_kinova/simular_brazo.sh --stockfish /usr/games/stockfish
```

El lanzador carga ROS y Kortex en cada arranque. Su implementación comparte un script con WSL, pero el comando de Ubuntu funciona con Bash y no invoca Windows. Esperar a que RViz muestre el tablero y a que la interfaz indique el turno de blancas. Probar `e2` → `e4`. Tras la respuesta del motor, comprobar que vuelve a habilitarse el turno. Cerrar la interfaz de Kinova para finalizar.

Consultar [pruebas y límites](../CONTEXTO.md#evidencia-y-pruebas) y [comandos del brazo](comandos/kinova.md). Las validaciones registradas se realizaron bajo WSL. La instalación desde cero en Ubuntu nativo queda por verificar en un equipo del grupo.
