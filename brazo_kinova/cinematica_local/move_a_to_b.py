#!/usr/bin/env python3
"""
Mueve el TCP del Gen3 Lite desde un punto A hasta un punto B.
Los puntos son (x, y, z) en metros, en el frame base_link.

Uso:
    python3 move_a_to_b.py --check    verifica la IK sin ROS y sin robot
    python3 move_a_to_b.py            mueve el brazo de A a B

Editar PUNTO_A y PUNTO_B abajo para cambiar el movimiento.
"""
import math
import sys
import time

import numpy as np

from kinematics import (inverse_kinematics, fk, rpy_to_matrix,
                        R_GRIPPER_DOWN, R_PICK_DRINK, JOINT_LIMITS)

# ---------------------------------------------------------------- parametros
PUNTO_A = (0.50, 0.00, 0.2)   # (x, y, z) en metros, frame base_link
PUNTO_B = (0.23,-0.30,0.2)

# Orientacion del gripper: COMO llega la herramienta al punto.
# Descomentar UNA sola linea (la ultima asignacion es la que vale).
#
# Como leerla: la tercera columna de la matriz es el eje por donde apunta el
# gripper. El roll define CUANTO se inclina respecto de la vertical
# (roll = 180 - N para N grados de inclinacion) y el yaw define HACIA DONDE:
#   yaw  90 -> se inclina adelante (+x)     yaw   0 -> a la izquierda (-y)
#   yaw 180 -> se inclina a la derecha (+y) yaw -90 -> hacia atras (-x)
#
# rpy_to_matrix toma RADIANES: usar siempre math.radians().
# Al cambiar la orientacion hay que volver a correr --check, porque cambia
# que puntos son alcanzables. Inclinar el gripper reduce el alcance cerca de
# la base: con 45 grados, x=0.20 y x=0.25 no llegan a alturas bajas.

#ORIENTACION = R_PICK_DRINK      # tomar bebida de la mesa: 59.7 grados, hacia adelante
#ORIENTACION = R_GRIPPER_DOWN  # vertical hacia abajo (fichas de ajedrez)
# ORIENTACION = None            # libre: mas alcance pero el gripper queda
#                               # inclinado como salga; NO sirve para agarrar
##
# variantes armadas a mano:
#ORIENTACION = rpy_to_matrix(math.radians(180), 0, 0)                  # vertical (= R_GRIPPER_DOWN)
#ORIENTACION = rpy_to_matrix(math.radians(135), 0, math.radians(90))   # 45 grados adelante (+x)
ORIENTACION = rpy_to_matrix(math.radians(135), 0, 0)                  # 45 grados izquierda (-y)
# ORIENTACION = rpy_to_matrix(math.radians(135), 0, math.radians(180))  # 45 grados derecha (+y)
# ORIENTACION = rpy_to_matrix(math.radians(150), 0, math.radians(90))   # 30 grados adelante
# ORIENTACION = rpy_to_matrix(math.radians(90), 0, math.radians(90))    # horizontal al frente

# --- pinza -------------------------------------------------------------
# Si es True el script hace recoger-y-dejar: abre, va a A, cierra (toma la
# ficha), va a B, abre (la suelta). Si es False solo mueve A -> B sin tocar
# la pinza.
TOMAR_PIEZA = True

# El valor del comando es directamente el angulo del dedo en RADIANES, no
# una fraccion. Medido en este robot: 0.0 -> dedo en 0.009 rad (tope de
# apertura), 0.855 -> mordazas en contacto. Apertura = 0.855 - comando.
PINZA_ABIERTA = 0.55    # apertura de 0.305 rad
PINZA_CERRADA = 0.90    # el dedo se frena solo al llegar a la ficha
FUERZA_CERRAR = 40.0    # cuanto aprieta; subir si se resbala, bajar si marca
FUERZA_ABRIR = 50.0
PAUSA_PINZA = 1.5       # segundos para que la pinza termine de moverse

DURACION = 3.0                 # segundos que tarda cada tramo
PAUSA = DURACION + 0.5         # espera real tras publicar; debe superar
                               # DURACION o el siguiente comando interrumpe


# ------------------------------------------------------------ verificacion
def verificar(puntos):
    """Resuelve la IK de cada punto e informa. No necesita ROS ni el robot.
    Devuelve True solo si todos los puntos son alcanzables."""
    limites = np.array(JOINT_LIMITS)
    q = None
    todo_ok = True

    for nombre, p in puntos:
        q, ok, err = inverse_kinematics(np.array(p), ORIENTACION, q0=q)
        error_mm = np.linalg.norm(fk(q)[:3, 3] - np.array(p)) * 1000
        margen = np.degrees(
            np.minimum(q - limites[:, 0], limites[:, 1] - q).min()
        )
        print(f"{nombre}: {p}")
        print(f"  alcanzable      : {ok}")
        print(f"  error residual  : {err:.2e}")
        print(f"  error posicion  : {error_mm:.4f} mm")
        print(f"  margen a limites: {margen:.1f} grados")
        print(f"  juntas (grados) : {np.degrees(q).round(1)}")
        if not ok:
            todo_ok = False
            print("  >>> NO ALCANZABLE: fuera del espacio de trabajo con esta")
            print("      orientacion, o demasiado cerca de una singularidad.")
        elif margen < 5.0:
            print("  >>> ATENCION: muy cerca de un limite articular.")
        print()

    return todo_ok


# -------------------------------------------------------------- movimiento
def mover():
    import rclpy
    from rclpy.node import Node
    from rclpy.action import ActionClient
    from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint
    from builtin_interfaces.msg import Duration
    from control_msgs.action import GripperCommand
    from sensor_msgs.msg import JointState

    rclpy.init()
    nodo = Node('move_a_to_b')
    pub = nodo.create_publisher(
        JointTrajectory, '/joint_trajectory_controller/joint_trajectory', 10
    )
    cliente_pinza = ActionClient(
        nodo, GripperCommand, '/gen3_lite_2f_gripper_controller/gripper_cmd'
    )

    def leer_juntas_actuales(timeout=5.0):
        """Lee /joint_states y devuelve las 6 juntas, o None.

        Importa para el warm-start: si la IK arranca sin semilla puede
        resolver el mismo punto con otra configuracion de brazo (hasta 184
        grados de diferencia medidos en este robot) y el primer movimiento
        se convierte en una reconfiguracion completa de la muneca. Partiendo
        del estado real, el brazo se queda en la configuracion que ya tiene.

        OJO: el campo 'name' no viene en orden, hay que mapear por nombre.
        """
        caja = {}
        sub = nodo.create_subscription(
            JointState, '/joint_states', lambda m: caja.setdefault('m', m), 10
        )
        fin = time.time() + timeout
        while time.time() < fin and 'm' not in caja:
            rclpy.spin_once(nodo, timeout_sec=0.05)
        nodo.destroy_subscription(sub)
        if 'm' not in caja:
            return None
        mapa = dict(zip(caja['m'].name, caja['m'].position))
        try:
            return np.array([mapa[f'joint_{i}'] for i in range(1, 7)])
        except KeyError:
            return None

    def terminar(ok):
        nodo.destroy_node()
        rclpy.shutdown()
        return ok

    # Esperar a que el controlador este escuchando. Sin esto el script puede
    # publicar antes de que exista el suscriptor y el comando se pierde.
    nodo.get_logger().info('Esperando al joint_trajectory_controller...')
    for _ in range(50):
        if pub.get_subscription_count() > 0:
            break
        rclpy.spin_once(nodo, timeout_sec=0.1)
    else:
        nodo.get_logger().error(
            'Nadie escucha /joint_trajectory_controller/joint_trajectory. '
            'El driver no esta levantado o el controlador no esta activo.'
        )
        return terminar(False)
    nodo.get_logger().info('Controlador conectado.')

    if TOMAR_PIEZA and not cliente_pinza.wait_for_server(timeout_sec=5.0):
        nodo.get_logger().error(
            'No aparece el action server de la pinza '
            '(/gen3_lite_2f_gripper_controller/gripper_cmd). '
            'Poner TOMAR_PIEZA = False para mover sin pinza.'
        )
        return terminar(False)

    def pinza(posicion, fuerza, etiqueta):
        """Una linea para abrir o cerrar la pinza."""
        if not TOMAR_PIEZA:
            return
        meta = GripperCommand.Goal()
        meta.command.position = posicion
        meta.command.max_effort = fuerza
        cliente_pinza.send_goal_async(meta)
        nodo.get_logger().info(
            f'  pinza: {etiqueta} (comando {posicion}, fuerza {fuerza:.0f})'
        )
        time.sleep(PAUSA_PINZA)

    def ir_a(nombre, punto, q_previa):
        """Resuelve la IK y publica la trayectoria. Devuelve q o None."""
        q, ok, err = inverse_kinematics(np.array(punto), ORIENTACION,
                                        q0=q_previa)
        if not ok:
            nodo.get_logger().error(
                f'IK no convergio para el punto {nombre} {punto} '
                f'(error={err:.4f}). No se envia nada al robot.'
            )
            return None

        msg = JointTrajectory()
        msg.header.stamp = nodo.get_clock().now().to_msg()
        msg.joint_names = ['joint_1', 'joint_2', 'joint_3',
                           'joint_4', 'joint_5', 'joint_6']
        pto = JointTrajectoryPoint()
        pto.positions = q.tolist()
        # time_from_start lleva segundos ENTEROS y nanosegundos por separado;
        # pasar 1.5 en 'sec' falla, por eso se parte el valor.
        pto.time_from_start = Duration(
            sec=int(DURACION), nanosec=int(round((DURACION % 1) * 1e9))
        )
        msg.points = [pto]

        pub.publish(msg)
        nodo.get_logger().info(
            f'Punto {nombre} {punto} -> juntas (grados) '
            f'{np.degrees(q).round(1)}'
        )
        time.sleep(PAUSA)
        return q

    # Semilla inicial = postura real del brazo, para no reconfigurar la
    # muneca en el primer movimiento.
    q_inicial = leer_juntas_actuales()
    if q_inicial is None:
        nodo.get_logger().warn(
            'No se pudo leer /joint_states; la IK arranca sin semilla y el '
            'primer movimiento puede cambiar mucho la postura del brazo.'
        )
    else:
        nodo.get_logger().info(
            f'Postura actual (grados): {np.degrees(q_inicial).round(1)}'
        )

    # Secuencia: abrir, ir a A, cerrar (tomar), ir a B, abrir (soltar).
    pinza(PINZA_ABIERTA, FUERZA_ABRIR, 'abriendo')

    q = ir_a('A', PUNTO_A, q_inicial)
    if q is None:
        return terminar(False)

    pinza(PINZA_CERRADA, FUERZA_CERRAR, 'cerrando, ficha tomada')

    q = ir_a('B', PUNTO_B, q)
    if q is None:
        return terminar(False)

    pinza(PINZA_ABIERTA, FUERZA_ABRIR, 'abriendo, ficha soltada')

    nodo.get_logger().info('Movimiento A -> B terminado.')
    return terminar(True)


if __name__ == '__main__':
    puntos = [('Punto A', PUNTO_A), ('Punto B', PUNTO_B)]

    if '--check' in sys.argv:
        ok = verificar(puntos)
        print('RESULTADO:', 'todos los puntos son alcanzables' if ok
              else 'HAY PUNTOS NO ALCANZABLES, corregir antes de mover')
        sys.exit(0 if ok else 1)

    # Antes de mover siempre se verifica; si algo falla no se toca el robot.
    if not verificar(puntos):
        print('Abortado: corregir los puntos antes de mover el robot.')
        sys.exit(1)
    sys.exit(0 if mover() else 1)
