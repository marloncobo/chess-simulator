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
de referencia de la pieza cuando tengas las medidas. Para iniciar solo el brazo, usa
`simular_brazo_wsl.cmd --sin-tablero`.

## Mover una pieza entre casillas en modo manual (sin `--stockfish`)

El panel **Piezas del tablero** arranca con un rey blanco en `e4`, una
torre negra en `b5` y un peón blanco en `f6`. Selecciona una casilla, un tipo
y un color y pulsa **Añadir o actualizar**. Pulsa una fila del inventario para
cargar sus datos en el editor o usa **Quitar** para dejar esa casilla libre.
El editor se bloquea durante un traslado.

Escribe **Origen** y **Destino** en el panel de traslado y pulsa **Mover entre
casillas**. Prueba **e4 → e5** para mover solo el rey. **e5 → b5** debe
rechazarse porque la torre ocupa `b5`. Para probar una obstrucción, añade
piezas a ambos lados de la casilla de agarre y repite la orden: MoveIt puede
encontrar una trayectoria libre o detenerse en el paso que entra en colisión.

Las entradas de `piezas_editables` en `escena_virtual.json` definen la posición
que restaura **Reiniciar simulación**. Cada entrada tiene `casilla`, `tipo`
y `color`. La configuración anterior de una sola pieza sigue siendo válida
cuando el archivo solo usa `casilla_pieza`, `tipo_pieza` y `color_pieza`.

La simulación reutiliza la secuencia de [agarre.py](../brazo_kinova/control/agarre.py) y los ajustes de
[agarre.json](../brazo_kinova/config/agarre.json). Se aproxima a **Y = 0.23 m**, abre, baja a **Y = 0.13 m**,
cierra, sube, traslada, baja a **Y = 0.13 m**, suelta, sube y se retira a un
punto lateral fuera del tablero. La retirada provisional de la simulación
se encuentra en **X = 0.20 m, Y = 0.30 m, Z = −0.23 m** con el tablero actual.
Estas alturas corresponden al montaje de la pinza en la interfaz XYZ.
Si MoveIt o la pinza rechazan un paso, la secuencia se detiene ahí.
La GUI adapta las posiciones al modelo ficticio, que abre al aumentar el
ángulo. Tanto los botones de la pinza como el ciclo usan esa adaptación.

MoveIt usa cilindros del tamaño aproximado de cada modelo. Solo los dedos
pueden tocar la pieza activa durante el agarre y la colocación. Al cerrar,
la geometría se adjunta al efector y se comprueba durante la trayectoria.
Al abrir, vuelve al tablero en el destino. RViz usa las mallas 3D para mostrar
las mismas ubicaciones. El agarre es cinemático; la simulación carece de
física de contacto y de capturas.

Si el ciclo falla antes de agarrar, la pieza se conserva en el origen.
Si falla mientras la lleva, queda en la pinza hasta reiniciar. Si falla en
la retirada después de soltar, queda en el destino. Ante un fallo de
sincronización con MoveIt, usa **Reiniciar simulación**.

El mensaje del ciclo indica origen, destino, paso y fase del fallo. Para
una ruta rechazada, muestra el código de MoveIt, el mejor porcentaje
cartesiano cuando está disponible y los problemas de orientación o contacto
que el planificador haya registrado. Un fallo en la fase de ejecución puede
ocurrir después de que el brazo haya empezado a moverse.

Con `--sin-gui`, el publicador conserva las piezas fijas de la configuración
para las pruebas por terminal.

Si la GUI informa que no encontró una postura, prueba **Permitir giro de
pinza hacia abajo**. En la simulación, MoveIt puede buscar el destino girando
la muñeca alrededor del eje vertical. Las subidas y bajadas conservan el
giro elegido. Se mantienen los límites articulares y la comprobación de
colisiones. Algunas casillas pueden seguir fuera de alcance.

Activa **Permitir inclinación en el traslado** dentro del panel de casillas
para usar esa búsqueda durante el ciclo completo. Se prueban inclinaciones
de 15°, 30° y 45° si la postura preferida falla. Los descensos y ascensos
mantienen la orientación del tramo anterior y se ejecutan en línea recta.
Tras depositar la pieza y subir, el brazo puede recuperar la orientación
vertical durante la retirada. Las colisiones siguen activas. Esta opción
solo está disponible en la simulación.

Para aislar un problema de alcance, escribe las coordenadas en la ventana
XYZ y pulsa **Mover XYZ con inclinación**. Si la postura vertical falla,
la simulación prueba inclinaciones de 15°, 30° y 45° hacia el destino con
colisiones activadas. Este movimiento manual no ejecuta un ciclo de agarre
ni cambia las alturas programadas del ciclo. Para probar la aproximación de
`h1`, usa **X = 0.50, Y = 0.23, Z = 0.175**.

Para añadir la escena a una sesión ROS iniciada manualmente, carga sus entornos
y el mismo `ROS_DOMAIN_ID` en Ubuntu, y ejecuta `python3 -m brazo_kinova.simulacion.escena_virtual`
desde la raíz del proyecto. Puedes elegir otro JSON con `--config RUTA`.
Cerrar ese programa detiene la publicación de marcas; RViz puede conservar
las que ya recibió. Los obstáculos permanecen en MoveIt hasta reiniciarlo.
Volver a ejecutarlo actualiza únicamente el tablero y las piezas fijas que publique ese archivo de configuración.

En Ubuntu, `bash brazo_kinova/simular_brazo.sh` usa `~/ros2_ws` como workspace
predeterminado. El lanzador de Windows tiene otra ruta predeterminada. Para indicar explícitamente el espacio de trabajo desde Ubuntu:

```bash
# Desde la raíz del clon en Ubuntu
bash brazo_kinova/simular_brazo_wsl.sh --workspace "$HOME/ros2_ws"
```

También admite `KINOVA_WS` como variable de entorno Linux, `--sin-rviz`,
`--sin-gui` y `--help`. Por ejemplo, desde PowerShell:

```powershell
.\brazo_kinova\simular_brazo_wsl.cmd --workspace /home/tu_usuario/ros2_ws
```

Para usar otra distribución, define `KINOVA_WSL_DISTRO` en Windows. La GUI y ROS
usan Python de Ubuntu, no la `.venv` de Windows. No se requiere abrir VS Code en
WSL para iniciar el archivo `.cmd`.

Pulsa **Reiniciar simulación** en la ventana XYZ para volver a la postura y
la escena iniciales, incluso si una orden está en curso o quedó una pieza
en la pinza. El lanzador cierra los procesos de esa sesión y abre nuevamente
RViz y la ventana XYZ con el mismo workspace y dominio ROS.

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
