# Simulación desde Windows + Ubuntu WSL

Este lanzador comparte la implementación con `simular_brazo.sh`; cada
colaborador puede elegir su workspace. Requiere Ubuntu-22.04 con ROS Humble, MoveIt,
`python3-tk`, WSLg y el workspace Kortex ya compilado.

Desde Windows, abre `brazo_kinova/simular_brazo_wsl.cmd` con doble clic o
ejecútalo desde PowerShell en la raíz del proyecto.

```powershell
.\brazo_kinova\simular_brazo_wsl.cmd
```

El lanzador inicia MoveIt con
hardware ficticio, espera hasta 60 segundos por `/move_action`, abre RViz sin
la animación de trayectoria y abre la interfaz XYZ. No instala ni compila nada.
El modelo es Kinova Gen3 Lite de seis articulaciones con su pinza Gen3 Lite 2F.
Requiere `kinova_gen3_lite_moveit_config`. Se inicia `kortex_bringup
gen3_lite.launch.py` con hardware ficticio y después MoveIt del Lite. El grupo
de planificación es `arm`; no se usa el modelo Gen3 con Robotiq.

También inicia el tablero virtual, de 40 × 40 cm con casillas de 5 cm.
Su referencia medida es **a8** en **X = 0.150 m** y **Z = −0.175 m** de la
interfaz XYZ. La fila 8 es la más cercana a la base. La línea entre las
columnas d y e queda en **Z = 0**. Estas medidas salen de
[base_tablero.json](../brazo_kinova/config/base_tablero.json).

La superficie se sitúa provisionalmente en −0.05 m respecto a la base
para que la geometría simulada de la pinza pueda bajar a Y = 0.13 m.
Consulta [escena_virtual.json](../brazo_kinova/config/escena_virtual.json) para ajustar esa cota y las dimensiones
del cilindro cuando tengas las medidas. Para iniciar solo el brazo, usa
`simular_brazo_wsl.cmd --sin-tablero`.

## Mover una pieza entre casillas

En la ventana XYZ, escribe el **Origen** y el **Destino** y pulsa **Mover entre
casillas**. Puedes reproducir las pruebas del montaje real con **e4 → e5** y
**d4 → g1**. Cada intento coloca el cilindro en el origen indicado.

La simulación reutiliza la secuencia de [agarre.py](../brazo_kinova/control/agarre.py) y los ajustes de
[agarre.json](../brazo_kinova/config/agarre.json). Se aproxima a **Y = 0.23 m**, abre, baja a **Y = 0.13 m**,
cierra, sube, traslada, baja a **Y = 0.13 m**, suelta, sube y se retira a un
punto lateral fuera del tablero. La retirada provisional de la simulación
se encuentra en **X = 0.20 m, Y = 0.30 m, Z = −0.23 m** con el tablero actual.
Estas alturas corresponden al montaje de la pinza en la interfaz XYZ.
Si MoveIt o la pinza rechazan un paso, la secuencia se detiene ahí.
La GUI adapta las posiciones al modelo ficticio, que abre al aumentar el
ángulo. Tanto los botones de la pinza como el ciclo usan esa adaptación.

RViz muestra el cilindro siguiendo la pinza después del cierre y en la casilla
de destino después de la apertura. La pieza es una marca visual durante este
ciclo y el tablero sigue siendo un obstáculo en MoveIt. Si se lanza con
`--sin-gui`, la escena conserva el cilindro fijo como obstáculo para las
pruebas por terminal.

Para añadir la escena a una sesión ROS iniciada manualmente, carga sus entornos
y el mismo `ROS_DOMAIN_ID` en Ubuntu, y ejecuta `python3 -m brazo_kinova.simulacion.escena_virtual`
desde la raíz del proyecto. Puedes elegir otro JSON con `--config RUTA`.
Cerrar ese programa detiene la publicación de marcas; RViz puede conservar
las que ya recibió. Los obstáculos permanecen en MoveIt hasta reiniciarlo.
Volver a ejecutarlo actualiza únicamente los dos objetos
con identificadores `semillero_tablero_virtual` y `semillero_pieza_virtual`.

En Ubuntu, `bash brazo_kinova/simular_brazo.sh` usa `~/ros2_ws` como workspace
predeterminado. Para el lanzador de Windows, la ruta por defecto es `~/kinova_revision/ros2_ws`. Para cambiarla, desde Ubuntu:

```bash
cd /mnt/c/Users/Usuario/Desktop/chess-simulator
bash brazo_kinova/simular_brazo_wsl.sh --workspace "$HOME/ros2_ws"
```

También admite `KINOVA_WS` como variable de entorno Linux, `--sin-rviz`,
`--sin-gui` y `--help`. Por ejemplo, desde PowerShell:

```powershell
.\brazo_kinova\simular_brazo_wsl.cmd --workspace /home/semillero/ros2_ws
```

Para usar otra distribución, define `KINOVA_WSL_DISTRO` en Windows. La GUI y ROS
usan Python de Ubuntu, no la `.venv` de Windows. No se requiere abrir VS Code en
WSL para iniciar el archivo `.cmd`.

Cierra la GUI o pulsa Ctrl+C en la terminal para terminar la sesión. El lanzador
solo envía señales a los grupos de procesos que creó; no cierra otras aplicaciones
ROS por nombre. Mantén la terminal abierta mientras lo usas.

Usa comunicación ROS local y dominio 73 por defecto. Puedes elegir otro dominio
con `ROS_DOMAIN_ID` en Ubuntu. No ejecutes otros controladores en ese mismo dominio;
el bloqueo evita duplicados de este lanzador, pero no detecta lanzamientos manuales.
La espera inicial comprueba MoveIt, no garantiza que todos los controladores estén
listos: ante un error de ejecución revisa la salida de la terminal.

Si falta el workspace o un paquete, el error aparece en la terminal; el lanzador
de Windows mantiene visible el mensaje al fallar.
