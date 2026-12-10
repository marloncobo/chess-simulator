# Cinemática local del Kinova Gen3 Lite

Código guardado como referencia. **No está conectado** al flujo de
`brazo_kinova` ([control](../control) y [simulación](../simulacion))
ni se usa todavía con el robot físico.

## Archivos

### `kinematics.py`
Cálculos del brazo, sin ROS y sin mover nada.

- **Cinemática directa** (`fk`): de los 6 ángulos de las articulaciones a la
  posición y orientación de la pinza.
- **Cinemática inversa** (`inverse_kinematics`): de un punto (x, y, z) y una
  orientación a los 6 ángulos. Es numérica (Levenberg-Marquardt): prueba,
  corrige y repite desde varias semillas hasta acercarse al punto.
- Usa los parámetros Denavit-Hartenberg oficiales del Gen3 Lite (manual de
  Kinova, tabla 50) y los límites de las articulaciones `joint_1`…`joint_6`.
- Orientaciones listas: `R_GRIPPER_DOWN` (pinza vertical hacia abajo),
  `R_IDENTITY` y `R_PICK_DRINK`.

### `move_a_to_b.py`
Recoger y dejar: abre la pinza, va al punto A, cierra, va al punto B y abre.

- `PUNTO_A`, `PUNTO_B` y `ORIENTACION` se editan dentro del archivo.
- `python3 brazo_kinova/cinematica_local/move_a_to_b.py --check` solo verifica si los puntos son
  alcanzables. No necesita ROS ni el robot.
- Sin `--check`, publica los ángulos directamente en
  `/joint_trajectory_controller/joint_trajectory` y controla la pinza con
  `/gen3_lite_2f_gripper_controller/gripper_cmd`. **No pasa por MoveIt.**
- Los valores de la pinza (`PINZA_ABIERTA`, `PINZA_CERRADA`, fuerzas) se
  midieron en el robot real.

## Advertencias

- **Mide hasta la punta de la pinza (TCP).** `mover_xyz.py` y
  `evaluar_alcance.py` miden hasta `end_effector_link` (el montaje de la
  pinza). Entre ambos hay unos 13 cm a lo largo de la pinza: el mismo
  (x, y, z) **no** es el mismo punto físico en los dos programas.
- **No evita el tablero ni ningún obstáculo.** No conoce la escena de MoveIt
  (`escena_virtual.py`) ni comprueba colisiones.
- El movimiento entre puntos es un salto directo de ángulos: la ruta de la
  pinza en el espacio no está controlada (no sube ni baja en línea recta).
- No usa el grupo `arm` ni `end_effector_link` de MoveIt.
- Coordenadas en el frame `base_link`, en metros.
