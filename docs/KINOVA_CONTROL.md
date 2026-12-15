# Control XYZ y coordenadas del Kinova Gen3 Lite

## Mover el brazo desde la ventana XYZ

Primero introduce una coordenada despejada y pulsa **Preparar pinza hacia abajo**.
Este botón también mueve el montaje al XYZ escrito: no solo gira la muñeca.
Empieza con `(X=0.25, Y=0.30, Z=0)` en la GUI de la simulación Lite. Este primer movimiento orienta
la pinza y puede describir una curva. Después,
escribe la coordenada (o ajústala con − / +) y pulsa **Mover** o Enter. Las
coordenadas de la GUI están en metros respecto a la base:

- **X** adelante/atrás (positivo: adelante).
- **Y** altura (positivo: arriba).
- **Z** izquierda/derecha (positivo: izquierda).

La interfaz convierte `(X, Y, Z)` a `(X, Z, Y)` para ROS. Los ejes de RViz y
[escena_virtual.json](../brazo_kinova/config/escena_virtual.json) conservan la convención ROS: X adelante, Y izquierda,
Z arriba. Las coordenadas antiguas de la GUI requieren intercambiar Y y Z.

Los traslados usan una trayectoria cartesiana recta desde la postura actual,
conservando la orientación preparada y comprobando colisiones en la escena de
MoveIt. Se prueban hasta seis semillas de cinemática inversa dentro de los límites
del Lite y se priorizan las soluciones próximas a la postura actual. Son hipótesis
del solver, no posturas que se manden directamente al brazo. Si falla el primer
plan, se pueden probar hasta tres soluciones articulares de destino.

Si está marcada **Permitir ruta curva si falla la recta**, se comprueban primero
rutas completas por puntos intermedios: elevar/trasladar/bajar y rodeos alejados
de la base. Esos puntos se generan a partir del origen y destino; no están
prevalidados. MoveIt comprueba cada ruta con las colisiones y orientación activas.
Si ninguna ruta cartesiana completa funciona, se intenta planificación general
con orientación restringida. No se garantiza encontrar una ruta por existir
posturas válidas en ambos extremos.

Las órdenes de solo altura (misma X y Z lateral en la GUI, con margen de 2 mm)
siempre exigen una recta completa, aunque la opción de curvas esté marcada. No
se sustituye una bajada de agarre por un rodeo lateral.
No se ejecutan trayectorias parciales ni planes que MoveIt considere inválidos.
Desmarca esa opción para exigir una recta; el mensaje indica el porcentaje
calculado y pide un punto intermedio si no llega al 100 %.
Para el tablero, sube primero a una altura que
supere las piezas, trasládate y luego baja. El tablero y otros obstáculos deben
estar incorporados en la escena para que se comprueben sus colisiones.

Se fija el +Z del montaje hacia -Z de `base_link`, con giro de agarre fijo.
La preparación busca esa pose mediante IK y planifica a sus ángulos articulares;
los traslados mantienen una restricción de 5° por eje. XYZ se refiere a
`end_effector_link` (montaje de la pinza), no al
punto entre las puntas de los dedos; todavía falta calibrar ese punto de agarre.
Con altura `Y=0` en la GUI (`z=0` en ROS), las puntas quedan por debajo del plano de la base. La cuadrícula de
RViz es visual y no constituye un suelo ni un tablero de colisión.

El código de fallo general `99999` no significa necesariamente fuera de alcance.
`NO_IK_SOLUTION` indica que la búsqueda no encontró una postura válida con esa
orientación; no prueba por sí solo que sea imposible. El alcance no es una esfera
de radio fijo: depende de los ejes, límites, orientación y colisiones. En la prueba
del modelo Gen3 anterior, `(0.42, 0.11, 0.76)` no produjo una solución con la pinza
hacia abajo. Esos resultados y los antiguos puntos de trabajo no deben darse
por válidos para el Lite: hay que volver a comprobarlos.

Si ninguna semilla encuentra postura evitando colisiones, se hace una consulta
adicional sin filtro exclusivamente para diagnóstico y se comprueba su validez.
Esa postura jamás se ejecuta. Si se detectan contactos se muestran los objetos o
eslabones afectados. MoveIt comprueba los objetos de colisión registrados. Durante el ciclo de la GUI
simulada, las piezas tienen marcas visuales y cilindros de colisión. La pieza
activa se adjunta al efector durante el traslado.
Una colisión de esa postura de diagnóstico no demuestra que todas las soluciones
posibles estén en colisión.

El tablero virtual (40 × 40 cm) se ubica con la referencia medida de
[base_tablero.json](../brazo_kinova/config/base_tablero.json); la altura de su superficie todavía es estimada. No se ha
comprobado el acceso a las 64 casillas con esa ubicación.

Antes de ejecutar se rechazan planes con más de 180° de recorrido acumulado
en cualquier articulación. Esto evita vueltas completas; no garantiza el mínimo
recorrido global. Se mantiene el 20 % de velocidad y aceleración. El alcance
depende también de la orientación y de las colisiones.

Durante una orden no se permite enviar otra, tampoco con Enter. Si se agota
la espera se solicita cancelar y se mantiene el bloqueo hasta recibir resultado.
Cerrar la interfaz solicita cancelar; no sustituye una parada de emergencia.

La ventana se cierra con la X, `Ctrl + C` o `Ctrl + Z`. La simulación se cierra
con `Ctrl + C` en la terminal 1.


## Coordenadas de las casillas

`conversion.py` calcula el centro de cada casilla a partir de una casilla
medida en el robot ([base_tablero.json](../brazo_kinova/config/base_tablero.json)) y del lado de la casilla (5 cm):

```
coordenada de la casilla = referencia ± 0.05 · (casillas de diferencia)

X = 0.15 + (8 − fila) · 0.05          fila 8 = la más próxima a la base
Z = −0.175 + columna · 0.05           a = 0, b = 1, … h = 7
```

La calibración: la línea entre las columnas d y e está alineada con la base
(Z = 0) y el centro de la fila 8 queda en X = 0.15. Por eso el centro de a8 es
X = 0.15, Z = −0.175. Son coordenadas de la GUI de `mover_xyz.py` (montaje de
la pinza). La referencia es fija: no se suma a la posición en la que esté el
brazo, así que los errores no se acumulan de un movimiento a otro.

| Casilla | X | Z |
|---|---|---|
| a8 | 0.150 | −0.175 |
| h8 | 0.150 | +0.175 |
| e4 | 0.350 | +0.025 |
| a1 | 0.500 | −0.175 |
| h1 | 0.500 | +0.175 |

Para ver cualquier casilla (sin ROS): `python3 -m brazo_kinova.control.conversion e4 h1`.
Sin argumentos imprime las 64.

Alturas (Y de la GUI) en [agarre.json](../brazo_kinova/config/agarre.json): agarre y colocación en 0.13 y
aproximación en 0.23 (10 cm más arriba, para pasar sobre las piezas).
**Altura mínima: Y = 0.13.** `agarre.py` rechaza cualquier altura menor, tanto en
[agarre.json](../brazo_kinova/config/agarre.json) como en cualquier paso de la secuencia, antes de mover el brazo.

## Ciclo cámara → brazo

1. Inicia la prueba de dos cámaras y pide que guarde la detección:

   ```powershell
   .\.venv\Scripts\python.exe -m herramientas.probar_dos_camaras --sources 0 1 --detectar --guardar-deteccion datos/deteccion_brazo.json
   ```

   Cada vez que cambia la posición confirmada del tablero (sin cambios
   pendientes por confirmar) reescribe el JSON e imprime las piezas. Las
   casillas dudosas se guardan aparte.

2. Desde Ubuntu y la raíz del proyecto, revisa el plan. Este comando puede
   ejecutarse sin ROS y solo imprime los pasos.

   ```bash
   python3 -m brazo_kinova.control.ciclo datos/deteccion_brazo.json e4 e5
   ```

   Muestra la pieza, el centro de cada casilla y los pasos. Se niega si no hay
   pieza en el origen, si el destino está ocupado o si alguna de las dos es
   dudosa, y avisa si el color es dudoso o si el JSON tiene más de 60 s.

3. Para ejecutar con el brazo físico, carga la sesión de [ROS del brazo real](BRAZO_REAL_WSL.md) y añade `--confirmar`. Para probar el agarre con hardware ficticio, usa **Mover entre casillas** en la [GUI de simulación](KINOVA_SIMULACION_WSL.md).

Siempre se agarra en el centro de la casilla. Las demás piezas no son
obstáculos en MoveIt: el brazo sube a la altura de aproximación antes de
trasladarse.

## Versiones probadas (Ubuntu 22.04, ROS 2 Humble)

Esta combinación fue probada en RViz con la simulación y la ventana XYZ:

| Paquete | Versión |
|---|---|
| ros-humble-moveit-core | 2.5.10 |
| ros-humble-moveit-msgs | 2.2.3 |
| ros-humble-geometric-shapes | 2.3.4 |

Con versiones anteriores, `move_group` se cerraba al planificar o no arrancaba
(librería `libgeometric_shapes.so.2.3.4` no encontrada). Si actualizas ROS,
conserva estas tres versiones juntas.

Alcance observado en la simulación: X = 0.32 m, Y = 0.42 m se alcanza.
X = 0.80 m no se alcanza con la pinza hacia abajo; la ventana lo rechaza sin mover el brazo.
