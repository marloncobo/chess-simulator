#!/usr/bin/env bash
# Lanzador independiente para Ubuntu 22.04 en WSL. Siempre usa hardware ficticio.
set -eo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="$DIR/..${PYTHONPATH:+:$PYTHONPATH}"
WORKSPACE="${KINOVA_WS:-$HOME/kinova_revision/ros2_ws}"
CONFIG=kinova_gen3_lite_moveit_config
GUI=true
RVIZ=true
TABLERO=true
MOTOR=""
usage() {
  echo "Uso: bash simular_brazo_wsl.sh [--stockfish RUTA] [--workspace RUTA] [--sin-rviz] [--sin-gui] [--sin-tablero]"
}
while (($#)); do
  case "$1" in
    --workspace) [[ $# -ge 2 ]] || { usage; exit 2; }; WORKSPACE="$2"; shift 2 ;;
    --stockfish) [[ $# -ge 2 && -x "$2" ]] || { usage; exit 2; }; MOTOR="$2"; shift 2 ;;
    --sin-rviz) RVIZ=false; shift ;;
    --sin-gui) GUI=false; shift ;;
    --sin-tablero) TABLERO=false; shift ;;
    --help|-h) usage; exit 0 ;;
    *) usage; exit 2 ;;
  esac
done
if [[ -n "$MOTOR" ]]; then
  $GUI && $TABLERO || { usage; exit 2; }
  export KINOVA_FICTICIO=1
  python3 -c 'import chess.engine' || exit 1
fi
for setup in /opt/ros/humble/setup.bash "$WORKSPACE/install/setup.bash"; do
  if [[ ! -f "$setup" ]]; then
    echo "No existe $setup. Instala ROS o compila el workspace indicado." >&2
    exit 1
  fi
  source "$setup"
done
for command in ros2 python3 setsid flock; do
  command -v "$command" >/dev/null || { echo "Falta $command" >&2; exit 1; }
done
ros2 pkg prefix "$CONFIG" >/dev/null || exit 1
if $GUI; then
  python3 -c 'import tkinter, rclpy; from moveit_msgs.action import MoveGroup' || exit 1
fi
if $GUI || $RVIZ; then
  [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]] || {
    echo "No hay pantalla disponible. Abre Ubuntu con WSLg habilitado." >&2; exit 1;
  }
fi
# Mismos valores para todos los procesos de esta sesión; no usa el daemon ROS.
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-73}"
export ROS_LOCALHOST_ONLY=1
exec 9>"/tmp/chess-kinova-${UID}-${ROS_DOMAIN_ID}.lock"
flock -n 9 || { echo "Ya hay una sesión de este lanzador en el dominio $ROS_DOMAIN_ID." >&2; exit 1; }
pids=()
cleanup() {
  for pid in "${pids[@]}"; do kill -INT -- "-$pid" 2>/dev/null || true; done
  for ((i=0; i<50; i++)); do
    alive=false
    for pid in "${pids[@]}"; do kill -0 -- "-$pid" 2>/dev/null && alive=true; done
    $alive || break
    sleep 0.1
  done
  for pid in "${pids[@]}"; do kill -TERM -- "-$pid" 2>/dev/null || true; done
  sleep 1
  for pid in "${pids[@]}"; do kill -KILL -- "-$pid" 2>/dev/null || true; done
  for pid in "${pids[@]}"; do wait "$pid" 2>/dev/null || true; done
  pids=()
}
trap 'trap "" INT TERM; cleanup' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
start() { setsid "$@" 9>&- & pids+=("$!"); }
iniciar_simulacion() {
  echo "Iniciando Kinova Gen3 Lite con pinza Gen3 Lite 2F ficticios. Workspace: $WORKSPACE"
  echo "Dominio ROS: $ROS_DOMAIN_ID. Para cerrar todo: cierra la GUI o pulsa Ctrl+C."
  # En este paquete Lite, robot.launch.py solo inicia MoveIt: bringup publica
  # el modelo y pone en marcha ros2_control y los controladores ficticios.
  start ros2 launch kortex_bringup gen3_lite.launch.py robot_ip:=127.0.0.1 \
    use_fake_hardware:=true launch_rviz:=false
  directorio_logs="${ROS_LOG_DIR:-${ROS_HOME:-$HOME/.ros}/log}"
  mkdir -p -- "$directorio_logs"
  KINOVA_MOVEIT_LOG_DIR="$(mktemp -d "$directorio_logs/kinova-moveit-${ROS_DOMAIN_ID}-XXXXXX")"
  export KINOVA_MOVEIT_LOG_DIR
  # En Humble 2.5.10 el gestor destruye callbacks después de descargar el plugin.
  local -a entorno_moveit=()
  local plugin=/opt/ros/humble/lib/libmoveit_simple_controller_manager.so.2.5.10
  if [[ -f "$plugin" ]]; then
    entorno_moveit+=("LD_PRELOAD=$plugin${LD_PRELOAD:+:$LD_PRELOAD}")
  fi
  start env "${entorno_moveit[@]}" ROS_LOG_DIR="$KINOVA_MOVEIT_LOG_DIR" ros2 launch "$CONFIG" robot.launch.py robot_ip:=127.0.0.1 \
    use_fake_hardware:=true launch_rviz:=false
  # Espera el servidor de MoveIt antes de abrir la interfaz.
  python3 - <<'PY'
import rclpy
from rclpy.action import ActionClient
from moveit_msgs.action import MoveGroup
rclpy.init()
node = rclpy.create_node('esperar_moveit_wsl')
client = ActionClient(node, MoveGroup, '/move_action')
try:
    if not client.wait_for_server(timeout_sec=60):
        raise SystemExit('MoveIt no estuvo disponible en 60 s. Revisa los errores anteriores.')
finally:
    client.destroy()
    node.destroy_node()
    rclpy.shutdown()
PY
  # El controlador ficticio en WSL puede demorar la confirmación de trayectos largos.
  ros2 param set /move_group trajectory_execution.allowed_goal_duration_margin 5.0
  if $TABLERO; then
    opciones_escena=()
    if $GUI; then opciones_escena+=(--solo-tablero); fi
    start python3 -m brazo_kinova.simulacion.escena_virtual "${opciones_escena[@]}"
  fi
  if $TABLERO; then
    # No habilitar la GUI hasta confirmar que MoveIt conoce los obstáculos.
    python3 - "$GUI" <<'PY'
import sys
import time
import rclpy
from moveit_msgs.srv import GetPlanningScene
from moveit_msgs.msg import PlanningSceneComponents
from brazo_kinova.simulacion.escena_virtual import CONFIG, TABLERO, cargar_config, piezas_iniciales

rclpy.init()
node = rclpy.create_node('esperar_tablero_virtual')
client = node.create_client(GetPlanningScene, '/get_planning_scene')
try:
    limite = time.monotonic() + 20
    listo = False
    requeridos = {TABLERO}
    if sys.argv[1] == 'false':
        requeridos.update(p.objeto_id for p in piezas_iniciales(cargar_config(CONFIG)).values())
    while time.monotonic() < limite:
        if not client.wait_for_service(timeout_sec=1):
            continue
        request = GetPlanningScene.Request()
        request.components.components = PlanningSceneComponents.WORLD_OBJECT_NAMES
        future = client.call_async(request)
        rclpy.spin_until_future_complete(node, future, timeout_sec=1)
        if future.done():
            nombres = {o.id for o in future.result().scene.world.collision_objects}
            if requeridos <= nombres:
                listo = True
                break
        else:
            client.remove_pending_request(future)
        time.sleep(0.1)
    if not listo:
        raise SystemExit('No se confirmó el tablero virtual en MoveIt. Revisa la configuración de la escena.')
finally:
    node.destroy_node()
    rclpy.shutdown()
PY
    echo "Escena virtual confirmada."
  fi
  $RVIZ && start rviz2 -d "$DIR/config/brazo.rviz"
  if $GUI; then
    opciones_gui=(--simulado --reinicio-gestionado)
    if $TABLERO; then opciones_gui+=(--tablero-virtual); fi
    if [[ -n "$MOTOR" ]]; then opciones_gui+=(--stockfish "$MOTOR"); fi
    start python3 -m brazo_kinova.control.mover_xyz "${opciones_gui[@]}"
    pid_gui=$!
  fi
}

# Solo la GUI de hardware ficticio puede solicitar otra sesión con este código.
CODIGO_REINICIO_SIMULACION=75
while true; do
  pid_gui=""
  iniciar_simulacion
  terminado=""
  estado=0
  wait -n -p terminado "${pids[@]}" || estado=$?
  if [[ -z "$pid_gui" || "${terminado:-}" != "$pid_gui" || $estado != "$CODIGO_REINICIO_SIMULACION" ]]; then
    exit "$estado"
  fi
  echo "Reiniciando la simulación. Las ventanas se volverán a abrir."
  cleanup
done
