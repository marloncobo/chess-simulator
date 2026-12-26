# Chess Simulator · Contexto del proyecto

El proyecto combina visión artificial, reglas de ajedrez y control de un Kinova Gen3 Lite con pinza 2F. El flujo validado permite jugar con blancas contra Stockfish y ver en RViz cómo el brazo simulado mueve las piezas de ambos colores. Funciona sin cámaras y con hardware ficticio.

## Inicio rápido en Ubuntu 22.04 nativo

Desde la raíz del clon, con escritorio gráfico y un dominio ROS reservado para hardware ficticio. El lanzador usa el dominio 73 si no se define `ROS_DOMAIN_ID`.

```bash
bash brazo_kinova/simular_brazo.sh --stockfish /usr/games/stockfish
```

1. Esperar a que aparezcan RViz y la ventana de Kinova, y a que esta indique el turno de blancas.
2. Escribir `e2` en **Origen** y `e4` en **Destino**. Pulsar **Mover entre casillas**.
3. Esperar a que el brazo termine los dos traslados. Stockfish puede elegir una respuesta distinta en cada partida.
4. Si el ciclo se detiene, leer el paso y el motivo en la ventana. Usar **Reiniciar simulación** para volver a la posición inicial. Cerrar la ventana de Kinova termina la sesión.

El lanzador configura ROS 2 Humble y el espacio de trabajo `${KINOVA_WS:-$HOME/ros2_ws}`. Inicia los controladores con `use_fake_hardware:=true`, limita ROS al equipo local y carga MoveIt 2, la escena, RViz y la interfaz Tkinter. Con `--sin-rviz` se conserva la interfaz de control. Omitir `--stockfish` abre el modo manual con las piezas editables de ejemplo.

## Trabajo en equipo

Cada integrante trabaja en su propio clon y comparte los cambios con Git. Tras clonar, seguir la [instalación en Ubuntu](docs/INSTALACION_UBUNTU.md). Ajustar `KINOVA_WS` en la terminal si hace falta. Guardar notas y rutas de la máquina en `CONTEXTO_LOCAL.md`, excluido de Git. Revisar los cambios antes de compartirlos para evitar incluir calibraciones o datos personales.

Windows con WSL es una alternativa opcional, descrita en [Configuración de WSL](docs/CONFIGURACION_WSL.md). La sincronización entre carpetas de un mismo equipo es independiente de Git.

## Cómo se ejecuta un turno

| Componente | Responsabilidad |
|---|---|
| `chess_simulator/partida_stockfish.py` | `PartidaStockfish` mantiene la posición legal con python-chess, consulta el motor en segundo plano y expone la jugada UCI en `ultima_jugada`. |
| `brazo_kinova/simulacion/partida.py` | `PartidaSimulada` adapta el turno a la entrada manual, valida la posición de partida, identifica capturas y comprueba el inventario final. |
| `brazo_kinova/control/mover_xyz.py` | La GUI recibe la jugada, bloquea los controles y encadena las respuestas de MoveIt y de la pinza. |
| `brazo_kinova/control/agarre.py` y `conversion.py` | Generan la secuencia de agarre y convierten las casillas en coordenadas del brazo. |
| `brazo_kinova/simulacion/tablero_editable.py` y `escena_virtual.py` | Mantienen las piezas, los objetos de colisión, la pieza adjunta a la pinza y las marcas de RViz. |

La partida alterna entre `jugador → traslado → motor → colocar → traslado → jugador`. Si hay un resultado definitivo pasa a `fin`.

- **Blancas.** El tablero lógico incorpora la jugada después de comprobar el traslado. Solo entonces se consulta a Stockfish.
- **Negras.** Cuando el motor responde, la posición lógica ya incluye su jugada. Para validar el origen y detectar capturas, la simulación recupera la posición anterior en una copia del tablero.
- **Capturas.** MoveIt debe confirmar la eliminación de la víctima antes del agarre. En la captura al paso, la víctima ocupa una casilla distinta del destino. La retirada se simula eliminando el objeto de la escena.
- **Confirmación.** Depositar la pieza es insuficiente para liberar el turno. Deben concluir la retirada del brazo, la restauración de los permisos de contacto y la comprobación de casillas, tipos, colores y pinza vacía. Si falla una operación, el turno queda bloqueado.

## Geometría y límites

La referencia de casillas está en `brazo_kinova/config/base_tablero.json`, las alturas y la pinza en `agarre.json`, y la geometría virtual en `escena_virtual.json`. Las casillas miden 5 cm y la fila 8 es la más cercana a la base. La altura se refiere al montaje de la pinza, no a las puntas.

El modo Stockfish ficticio utiliza una orientación diagonal inicial de 45° y una altura de agarre y colocación de 0,145 m. Estos ajustes se aplican en memoria. Mantener separadas las calibraciones físicas y las de simulación. La validación cubre ejemplos concretos y no garantiza el alcance de todas las casillas en cualquier posición.

El enroque y la promoción están pendientes. Si el motor elige una de estas jugadas, la partida se detiene. La integración automática descrita aquí se limita al hardware ficticio.

## Visión artificial

El repositorio completo también permite detectar piezas, calibrar cámaras y representar posiciones en Pygame. `main.py` abre el selector de fotografías sin argumentos. Con las dependencias de visión instaladas, ajustar el índice según el dispositivo disponible.

```bash
python3 main.py --camara --source 1
```

`herramientas/deteccion_doble.py` integra observaciones de dos cámaras con la partida. En ese flujo, la posición observada debe estabilizarse para confirmar las jugadas. En la simulación se usan las confirmaciones del ciclo y el inventario virtual.

## Evidencia y pruebas

| Escenario validado | Blancas | Respuesta real de Stockfish | Resultado |
|---|---|---|---|
| Posición inicial | `e2e4` | `c7c5` | 32 piezas y turno habilitado |
| Posición preparada tras `e2e4 d7d5` | `e4d5` | `d8d5` | 30 piezas y turno habilitado |

Los ensayos se realizaron en Ubuntu 22.04 bajo WSL. Cada ensayo completó 16 trayectorias con MoveIt y hardware ficticio. Se hicieron sin RViz. En otra comprobación se verificó el arranque en ese entorno con RViz, la interfaz y 33 objetos en MoveIt, correspondientes al tablero y las 32 piezas. El repositorio completo conserva las trazas en `resultados/validacion_kinova_stockfish.txt`.

La selección de 64 pruebas automatizadas pasó en ROS Humble. Para repetirla desde la raíz del clon se necesita la carpeta `tests` del repositorio completo y `python-chess` en Linux.

```bash
source /opt/ros/humble/setup.bash
source "${KINOVA_WS:-$HOME/ros2_ws}/install/setup.bash"
export ROS_LOCALHOST_ONLY=1 ROS_DOMAIN_ID=84
python3 -m unittest tests.test_partida_simulada tests.test_partida_stockfish \
  tests.test_agarre tests.test_ciclo tests.test_escena_virtual tests.test_brazo_xyz
```

Para ampliar el contexto, consultar en el repositorio completo `docs/GUIA_USO.md`, `docs/GUIA_PROTOCOLO_UCI.md`, `docs/comandos/kinova.md` y `docs/ALCANCE_KINOVA_LITE.md`.
