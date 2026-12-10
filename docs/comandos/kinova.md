# Comandos del Kinova Gen3 Lite

Ejecuta los comandos desde la raíz del repositorio. Los lanzadores de simulación
cargan ROS y el workspace Kortex. Para ejecutar comandos ROS por separado,
carga los entornos en la terminal de Ubuntu.

## Arrancar la simulación

Desde PowerShell en Windows.

```powershell
.\brazo_kinova\simular_brazo_wsl.cmd
.\brazo_kinova\simular_brazo_wsl.cmd --workspace /home/tu_usuario/ros2_ws
```

Desde Ubuntu. Elige un solo lanzador por sesión.

```bash
bash brazo_kinova/simular_brazo.sh
bash brazo_kinova/simular_brazo_wsl.sh --workspace "$HOME/kinova_revision/ros2_ws"
```

En la ventana XYZ, prueba **Mover entre casillas** con **e4 → e5**.
Consulta la [guía de simulación](../KINOVA_SIMULACION_WSL.md) para WSL, los
ajustes de la escena y las opciones `--sin-gui`, `--sin-rviz` y `--sin-tablero`.

## Consultar posiciones y previsualizar el ciclo

Estos comandos solo imprimen coordenadas y pasos. Se pueden ejecutar en Ubuntu sin ROS.

```bash
python3 -m brazo_kinova.control.conversion e4 h1
python3 -m brazo_kinova.control.agarre e4 e5 --mostrar
python3 -m brazo_kinova.control.ciclo brazo_kinova/ejemplos/deteccion_ejemplo.json e4 e5
```

El ejemplo es un archivo histórico. Es normal que el ciclo avise que la lectura
tiene más de 60 segundos.

## Conectar al Kinova físico

Desde Ubuntu, con el workspace Kortex compilado. El lanzador abre el driver,
MoveIt, RViz y la ventana XYZ. Consulta primero la [guía del brazo físico](../BRAZO_REAL_WSL.md).

```bash
python3 -m brazo_kinova.real.conectar_brazo_real --workspace "$HOME/ros2_ws"
```

## Evaluar el alcance

Desde Ubuntu, con el entorno ROS cargado. La evaluación consulta MoveIt en
una sesión simulada y escribe un informe de alcance sin ejecutar movimientos.

```bash
python3 -m brazo_kinova.simulacion.evaluar_alcance --workspace "$HOME/kinova_revision/ros2_ws"
```

Consulta el [informe de alcance](../ALCANCE_KINOVA_LITE.md) para las opciones
de tamaño, altura y salida.
