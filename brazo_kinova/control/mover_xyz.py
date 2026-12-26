#!/usr/bin/env python3
"""
GUI mínima: escribe x, y, z (metros) y el brazo va a ese punto con MoveIt 2.

La GUI usa metros: X adelante, Y altura, Z izquierda/derecha.
Se convierte al frame ROS `base_link`: (X, Z, Y). El cliente Brazo mantiene
las coordenadas ROS (x adelante, y izquierda, z arriba).

Uso:
    Terminal 1 (simulación MoveIt + RViz):
        bash brazo_kinova/simular_brazo.sh

    Terminal 2:
        source /opt/ros/humble/setup.bash
        source ~/ros2_ws/install/setup.bash
        python3 -m brazo_kinova.control.mover_xyz --simulado
"""

import argparse
from collections import deque
import math
import os
from pathlib import Path
import copy
import queue
import re
import signal
import threading
import time
import tkinter as tk
from tkinter import ttk

import rclpy
from action_msgs.msg import GoalStatus
from control_msgs.action import GripperCommand
from geometry_msgs.msg import Pose
from moveit_msgs.action import MoveGroup, ExecuteTrajectory
from moveit_msgs.srv import GetCartesianPath, GetPositionIK, GetStateValidity
from moveit_msgs.msg import Constraints, JointConstraint, OrientationConstraint
from sensor_msgs.msg import JointState
from tf2_ros import Buffer, TransformListener, TransformException
from rcl_interfaces.msg import Log
from rclpy.action import ActionClient
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.signals import SignalHandlerOptions

GRUPO = "arm"                # grupo de planificación de gen3_lite.srdf
EEF = "end_effector_link"    # link que se lleva a la coordenada
BASE = "base_link"           # frame en el que se interpretan x, y, z
VELOCIDAD = 0.2              # fracción de la velocidad máxima
PASO = 0.01                  # cuánto suma o resta cada botón + / − (1 cm)
ESPERA_MAX = 60              # solicita cancelar; no habilita otra orden hasta recibir resultado
TOL_ORIENTACION = math.radians(5)
MAX_RECORRIDO_JOINT = math.pi  # rechaza planes con más de 180° acumulados por articulación
JOINTS = [f"joint_{i}" for i in range(1, 7)]
# Límites del URDF Gen3 Lite de Kortex. Solo se usan para las semillas de IK.
LIMITES_LITE = (2.68, 2.61, 2.61, 2.60, 2.53, 2.60)
PINZA = "/gen3_lite_2f_gripper_controller/gripper_cmd"
# Comando = ángulo de right_finger_bottom_joint en radianes (el URDF admite 0.0-0.96).
# Medidos en el robot real; los mismos que agarre.json y cinematica_local/move_a_to_b.py.
PINZA_ABIERTA, PINZA_CERRADA = 0.55, 0.90
LIMITE_PINZA_SIMULADA = 0.96
CODIGO_REINICIO_SIMULACION = 75
INCLINACIONES_SIMULADAS = (15, 30, 45)
FUERZA_ABRIR, FUERZA_CERRAR = 50.0, 40.0


def semillas_ik(inicial):
    """Hipótesis de búsqueda, nunca órdenes ni posturas intermedias ejecutadas."""
    actual = [inicial[n] for n in JOINTS]
    variantes = [actual, [0.0]*6]
    for signo in (-1, 1):
        valores = actual.copy()
        valores[1] += signo * 0.7
        valores[2] -= signo * 1.0
        variantes.append(valores)
        valores = actual.copy()
        valores[3] += signo * 1.0
        valores[5] -= signo * 1.0
        variantes.append(valores)
    resultado = []
    for valores in variantes:
        semilla = inicial.copy()
        semilla.update({n: max(-limite, min(limite, v))
                        for n, v, limite in zip(JOINTS, valores, LIMITES_LITE)})
        if semilla not in resultado:
            resultado.append(semilla)
    return resultado


def rutas_intermedias(origen, destino):
    """Candidatas cartesianas; MoveIt debe validar cada ruta completa."""
    def punto(x, y, z):
        p = copy.deepcopy(destino)
        p.position.x, p.position.y, p.position.z = float(x), float(y), float(z)
        return p

    sx, sy, sz = origen
    dx, dy, dz = destino.position.x, destino.position.y, destino.position.z
    # Una orden exclusivamente vertical nunca se convierte en un rodeo.
    if math.hypot(dx-sx, dy-sy) < 0.002:
        return []
    altura = max(sz, dz) + 0.05
    exterior = max(sx, dx, 0.18) + 0.055
    nivel = max(sz, dz)
    return [
        [punto(sx, sy, altura), punto(dx, dy, altura), destino],
        [punto(exterior, sy, nivel), punto(exterior, dy, nivel),
         punto(dx, dy, nivel), destino],
        [punto(sx, sy, altura), punto(exterior, sy, altura),
         punto(exterior, dy, altura), punto(dx, dy, altura), destino],
    ]


def orientacion_abajo(tolerancia=TOL_ORIENTACION, *, permitir_giro=False):
    """El +Z del montaje de la pinza Gen3 Lite 2F apunta a los dedos; Rx(pi) lo baja."""
    restriccion = OrientationConstraint()
    restriccion.header.frame_id = BASE
    restriccion.link_name = EEF
    restriccion.orientation.x = 1.0
    restriccion.orientation.w = 0.0
    restriccion.absolute_x_axis_tolerance = tolerancia
    restriccion.absolute_y_axis_tolerance = tolerancia
    restriccion.absolute_z_axis_tolerance = math.pi if permitir_giro else tolerancia
    restriccion.parameterization = OrientationConstraint.ROTATION_VECTOR
    restriccion.weight = 1.0
    return restriccion


def orientaciones_inclinadas(x, y):
    # Inclina el eje de la pinza hacia el destino, en el plano radial.
    azimut = math.atan2(y, x) / 2
    cos_a, sin_a = math.cos(azimut), math.sin(azimut)
    for grados in INCLINACIONES_SIMULADAS:
        mitad = math.radians(grados) / 2
        cos_i, sin_i = math.cos(mitad), math.sin(mitad)
        yield cos_a*cos_i, sin_a*cos_i, cos_a*sin_i, -sin_a*sin_i


def recorrido_articular(trayectoria, inicial):
    """Suma diferencias sin envolver ángulos: una vuelta de 2π debe detectarse."""
    nombres = list(trayectoria.joint_names)
    if set(nombres) != set(JOINTS) or not trayectoria.points:
        raise ValueError("La trayectoria no contiene las seis articulaciones esperadas.")
    anterior = [inicial[n] for n in nombres]
    recorrido = [0.0] * len(nombres)
    for punto in trayectoria.points:
        if len(punto.positions) != len(nombres) or not all(map(math.isfinite, punto.positions)):
            raise ValueError("MoveIt devolvió una trayectoria inválida.")
        for i, valor in enumerate(punto.positions):
            recorrido[i] += abs(valor - anterior[i])
        anterior = punto.positions
    return max(recorrido)

# Códigos de moveit_msgs/MoveItErrorCodes, con el significado práctico.
MENSAJES = {
    1: "Listo: el brazo llegó al punto.",
    -1: "MoveIt no encontró trayectoria hasta ese punto.",
    -4: "El controlador falló al ejecutar el movimiento.",
    -10: "La posición actual del brazo está en colisión; muévelo antes.",
    -12: "La postura de destino está en colisión.",
    -13: "La postura de destino incumple las restricciones de la trayectoria.",
    -14: "La postura calculada incumple las restricciones del objetivo.",
    -21: "MoveIt no pudo transformar las coordenadas entre los marcos de referencia.",
    -22: "MoveIt no pudo comprobar las colisiones.",
    -23: "MoveIt no dispone de un estado reciente de las articulaciones.",
    -25: "MoveIt perdió la comunicación con un componente.",
    -2: "MoveIt encontró una trayectoria y la descartó al validarla.",
    -3: "La escena cambió y la trayectoria dejó de ser válida.",
    -6: "La planificación agotó el tiempo disponible.",
    -7: "Movimiento cancelado.",
    -11: "La postura inicial no cumple la orientación. Prepara primero la pinza.",
    -31: "No se encontró una postura válida del Gen3 Lite con la pinza hacia abajo. Prueba un punto más cercano; el alcance depende también de la orientación y las colisiones.",
    99999: "MoveIt no pudo resolver la solicitud. Este fallo general no confirma que el punto esté fuera de alcance.",
}


NOMBRES_MOVEIT = {
    -1: "PLANNING_FAILED", -2: "INVALID_MOTION_PLAN", -3: "MOTION_PLAN_INVALIDATED_BY_ENVIRONMENT_CHANGE",
    -4: "CONTROL_FAILED", -6: "TIMED_OUT", -7: "PREEMPTED", -10: "START_STATE_IN_COLLISION",
    -11: "START_STATE_VIOLATES_PATH_CONSTRAINTS", -12: "GOAL_IN_COLLISION",
    -13: "GOAL_VIOLATES_PATH_CONSTRAINTS", -14: "GOAL_CONSTRAINTS_VIOLATED",
    -21: "FRAME_TRANSFORM_FAILURE", -22: "COLLISION_CHECKING_UNAVAILABLE",
    -23: "ROBOT_STATE_STALE", -25: "COMMUNICATION_FAILURE", -31: "NO_IK_SOLUTION",
    99999: "FAILURE",
}


def motivo_moveit(nombre, mensaje):
    """Reconoce diagnósticos explícitos de MoveIt sin inferir el motivo por el código."""
    if not nombre.startswith("moveit"):
        return None
    mensaje = mensaje.lower()
    if "orientation constraint violated" in mensaje:
        return "orientación"
    if "found a contact between" in mensaje or "collision between" in mensaje:
        return "colisión"
    if "waitforexecution timed out" in mensaje or "controller is taking too long" in mensaje:
        return "tiempo_controlador"
    return None


def inicio_registro_moveit():
    directorio = os.environ.get("KINOVA_MOVEIT_LOG_DIR")
    if not directorio:
        return None
    try:
        archivo = next(Path(directorio).glob("move_group_*.log"), None)
        return (archivo, archivo.stat().st_size) if archivo else None
    except OSError:
        return None


def motivos_del_registro(registro):
    if registro is None:
        return set()
    archivo, inicio = registro
    try:
        # Acota la lectura para que una ruta con muchos estados inválidos no bloquee la GUI.
        with archivo.open("rb") as log:
            log.seek(0, os.SEEK_END)
            log.seek(max(inicio, log.tell() - 128 * 1024))
            lineas = log.read().decode("utf-8", errors="replace")
    except OSError:
        return set()
    mensajes = re.findall(r"\[(moveit[^\]]*)\]: (.*)", lineas)
    return {motivo for nombre, mensaje in mensajes if (motivo := motivo_moveit(nombre, mensaje))}


def error_moveit(etapa, codigo, motivos=(), fraccion=None):
    nombre = NOMBRES_MOVEIT.get(codigo)
    identificador = f"{nombre}, {codigo}" if nombre else str(codigo)
    detalle = MENSAJES.get(codigo, "MoveIt devolvió un error sin descripción.")
    if "orientación" in motivos and codigo in (-1, -2, -11, -13, -14, 99999):
        detalle += " MoveIt registró puntos que excedían la tolerancia de orientación de la pinza."
    if "colisión" in motivos and codigo in (-1, -2, -10, -12, 99999):
        detalle += " MoveIt registró contactos durante la planificación."
    if "tiempo_controlador" in motivos and codigo in (-4, -6, 99999):
        detalle = "El controlador no confirmó el fin del movimiento a tiempo."
    if fraccion is not None and fraccion < .999999:
        detalle += f" Mejor ruta cartesiana: {fraccion:.0%}."
    if etapa != "Ejecución de la trayectoria":
        detalle += " No se ejecutó este tramo."
    return f"{etapa} ({identificador}). {detalle}"


class Brazo(Node):
    """Manda la coordenada al action /move_action de MoveIt."""

    def __init__(self, *, pinza_simulada=False):
        super().__init__("mover_xyz")
        self.pinza_simulada = pinza_simulada
        self.cliente = ActionClient(self, MoveGroup, "/move_action")
        self.ejecutor = ActionClient(self, ExecuteTrajectory, "/execute_trajectory")
        self.cartesiano = self.create_client(GetCartesianPath, "/compute_cartesian_path")
        self.ik = self.create_client(GetPositionIK, "/compute_ik")
        self.validez = self.create_client(GetStateValidity, "/check_state_validity")
        self.pinza = ActionClient(self, GripperCommand, PINZA)
        self.tf = Buffer()
        self.listener = TransformListener(self.tf, self)
        self.posiciones = {}
        self.ultima_lectura = 0.0
        self.create_subscription(JointState, "/joint_states", self.leer_estado, 10)
        self.ocupado = False
        self.goal_handle = None
        self.cerrando = False
        self.cancelado = False
        self.diagnostico_moveit = None
        self.create_subscription(Log, "/rosout", self.leer_diagnostico_moveit, 100)

    def leer_diagnostico_moveit(self, msg):
        if self.diagnostico_moveit is None:
            return
        inicio, motivos, _ = self.diagnostico_moveit
        instante = msg.stamp.sec * 1_000_000_000 + msg.stamp.nanosec
        if instante < inicio:
            return
        motivo = motivo_moveit(msg.name, msg.msg)
        if motivo:
            motivos.add(motivo)

    def leer_estado(self, msg):
        self.posiciones = dict(zip(msg.name, msg.position))
        self.ultima_lectura = time.monotonic()

    def mover(self, x, y, z, al_terminar, preparar=False, permitir_curva=True,
              permitir_giro=False, permitir_inclinacion=False):
        """Envía (x, y, z) sin bloquear; llama al_terminar(codigo) al acabar."""
        if self.ocupado:
            return
        inicial = self.posiciones.copy()
        if time.monotonic() - self.ultima_lectura > 2 or not all(n in inicial for n in JOINTS):
            al_terminar("No hay un estado reciente de las seis articulaciones.")
            return
        permitir_giro = permitir_giro and self.pinza_simulada
        permitir_inclinacion = permitir_inclinacion and self.pinza_simulada
        if not preparar:
            try:
                transformacion = self.tf.lookup_transform(BASE, EEF, rclpy.time.Time()).transform
                q = transformacion.rotation
                # Si el giro es libre, solo importa cuánto se inclina la pinza.
                componente = math.hypot(q.x, q.y) if permitir_giro or permitir_inclinacion else abs(q.x)
                error = 2 * math.acos(min(1.0, componente))
                limite_inclinacion = TOL_ORIENTACION
                if permitir_inclinacion:
                    limite_inclinacion += math.radians(INCLINACIONES_SIMULADAS[-1])
                if error > limite_inclinacion:
                    al_terminar("Primero pulsa Preparar pinza: la postura actual supera la inclinación admitida.")
                    return
            except TransformException:
                al_terminar("Aún no hay transformación de la pinza. Espera y vuelve a intentar.")
                return
        self.ocupado = True
        self.cancelado = False
        destino = Pose()
        destino.position.x, destino.position.y, destino.position.z = x, y, z
        destino.orientation = orientacion_abajo().orientation
        # En la formación inicial los dedos abiertos caben entre peones a 45°.
        if preparar and getattr(self, "agarre_diagonal", False) and permitir_giro:
            destino.orientation.x = math.cos(math.pi / 8)
            destino.orientation.y = math.sin(math.pi / 8)
        if not preparar:
            destino.orientation = q  # conserva la orientación ya preparada, sin reajustar la muñeca

        vertical = False
        rutas = []
        if not preparar:
            t = transformacion.translation
            vertical = math.hypot(x-t.x, y-t.y) < 0.002
        giro_en_tramo = permitir_giro and not vertical
        inclinacion_en_tramo = permitir_inclinacion and not vertical
        orientaciones_pendientes = deque()
        if giro_en_tramo:
            q_base = destino.orientation
            giro_base = math.atan2(q_base.y, q_base.x)
            for grados in (45, -45, 90, -90, 135, -135, 180):
                mitad = giro_base + math.radians(grados) / 2
                orientaciones_pendientes.append((math.cos(mitad), math.sin(mitad), 0.0, 0.0))
        if inclinacion_en_tramo:
            orientaciones_pendientes.extend(orientaciones_inclinadas(x, y))
        candidatos = []
        seleccion = 0
        mejor_fraccion = None

        goal = MoveGroup.Goal()
        goal.request.group_name = GRUPO
        goal.request.start_state.is_diff = True
        # Incluye también el estado de la pinza para comprobar colisiones en IK.
        goal.request.start_state.joint_state.name = list(inicial)
        goal.request.start_state.joint_state.position = list(inicial.values())
        if not preparar:
            if inclinacion_en_tramo:
                restriccion = orientacion_abajo(limite_inclinacion, permitir_giro=True)
            else:
                restriccion = orientacion_abajo(permitir_giro=giro_en_tramo)
                if vertical and (permitir_giro or permitir_inclinacion):
                    restriccion.orientation = q
            goal.request.path_constraints.orientation_constraints = [restriccion]
        goal.request.num_planning_attempts = 10
        goal.request.allowed_planning_time = 5.0
        goal.request.max_velocity_scaling_factor = VELOCIDAD
        goal.request.max_acceleration_scaling_factor = VELOCIDAD
        goal.planning_options.plan_only = True

        def terminar(codigo):
            self.ocupado = False
            self.goal_handle = None
            self.diagnostico_moveit = None
            al_terminar(codigo)

        def escuchar_moveit():
            self.diagnostico_moveit = (self.get_clock().now().nanoseconds, set(), inicio_registro_moveit())

        def informar_error(etapa, codigo, fraccion=None):
            def informar():
                if timer is not None:
                    self.destroy_timer(timer)
                if self.cancelado or self.cerrando:
                    terminar("Solicitud cancelada.")
                    return
                motivos = set()
                if self.diagnostico_moveit:
                    _, causas_ros, registro = self.diagnostico_moveit
                    motivos = causas_ros | motivos_del_registro(registro)
                mensaje = error_moveit(etapa, codigo, motivos, fraccion)
                self.get_logger().warning(mensaje)
                terminar(mensaje)

            # El resultado de la acción y /rosout se entregan por canales distintos.
            timer = self.create_timer(.15, informar) if self.diagnostico_moveit else None
            if timer is None:
                informar()

        def ejecutado(futuro):
            try:
                codigo = futuro.result().result.error_code.val
                if codigo == 1:
                    terminar(codigo)
                else:
                    informar_error("Ejecución de la trayectoria", codigo)
            except Exception as exc:
                terminar(f"Error de ejecución: {exc}")

        def planificado(futuro):
            try:
                resultado = futuro.result().result
                if resultado.error_code.val in (-1, -2, -31, 99999) and siguiente_postura():
                    return
                if resultado.error_code.val == 1:
                    ejecutar_plan(resultado.error_code.val, resultado.planned_trajectory)
                else:
                    etapa = "Planificación de la postura" if preparar else "Planificación de la ruta curva"
                    informar_error(etapa, resultado.error_code.val, mejor_fraccion)
            except Exception as exc:
                terminar(f"Error al revisar el plan: {exc}")

        def ejecutar_plan(codigo, trayectoria):
            try:
                if codigo != 1:
                    terminar(codigo)
                    return
                recorrido = recorrido_articular(trayectoria.joint_trajectory, inicial)
                if recorrido > MAX_RECORRIDO_JOINT:
                    if (preparar or (permitir_curva and not vertical)) and siguiente_postura():
                        return
                    terminar(f"Plan rechazado: una articulación recorrería {math.degrees(recorrido):.0f}°. Prueba un punto intermedio.")
                    return
                if self.cerrando or self.cancelado:
                    terminar("Sesión cerrada; no se ejecutó el plan.")
                    return
                orden = ExecuteTrajectory.Goal()
                orden.trajectory = trayectoria
                escuchar_moveit()
                self.ejecutor.send_goal_async(orden).add_done_callback(aceptar_ejecucion)
            except Exception as exc:
                terminar(f"Error al revisar el plan: {exc}")

        def aceptar_ejecucion(futuro):
            try:
                self.goal_handle = futuro.result()
                if self.goal_handle is None or not self.goal_handle.accepted:
                    terminar("MoveIt rechazó la ejecución.")
                    return
                if self.cerrando or self.cancelado:
                    self.goal_handle.cancel_goal_async()
                self.goal_handle.get_result_async().add_done_callback(ejecutado)
            except Exception as exc:
                terminar(f"Error al iniciar ejecución: {exc}")

        def aceptada(futuro):
            try:
                self.goal_handle = futuro.result()
                if self.goal_handle is None or not self.goal_handle.accepted:
                    terminar("MoveIt rechazó la solicitud de planificación antes de calcular una trayectoria.")
                    return
                if self.cerrando or self.cancelado:
                    self.goal_handle.cancel_goal_async()
                self.goal_handle.get_result_async().add_done_callback(planificado)
            except Exception as exc:
                terminar(f"Error de planificación: {exc}")

        def plan_curvo():
            if self.cerrando or self.cancelado:
                terminar("Solicitud cancelada; no se ejecutó el plan.")
            else:
                if self.diagnostico_moveit is None:
                    escuchar_moveit()
                self.cliente.send_goal_async(goal).add_done_callback(aceptada)

        def seleccionar_postura():
            restricciones = Constraints()
            for nombre in JOINTS:
                joint = JointConstraint()
                joint.joint_name = nombre
                joint.position = candidatos[seleccion][nombre]
                joint.tolerance_above = joint.tolerance_below = 0.001
                joint.weight = 1.0
                restricciones.joint_constraints.append(joint)
            goal.request.goal_constraints = [restricciones]

        def siguiente_postura():
            nonlocal seleccion
            if self.cancelado or self.cerrando or seleccion+1 >= min(3, len(candidatos)):
                return False
            seleccion += 1
            seleccionar_postura()
            self.get_logger().info('Probando otra solución articular del destino.')
            plan_curvo()
            return True

        def plan_recto(waypoints=None):
            if self.cancelado or self.cerrando:
                terminar('Solicitud cancelada; no se ejecutó el plan.')
                return
            # IK incremental desde la postura actual: evita cambiar de rama por
            # una solución aleatoria de OMPL. Nunca ejecuta una ruta parcial.
            peticion = GetCartesianPath.Request()
            peticion.header.frame_id = BASE
            peticion.start_state = goal.request.start_state
            peticion.group_name = GRUPO
            peticion.link_name = EEF
            peticion.waypoints = waypoints if waypoints is not None else [destino]
            peticion.max_step = 0.005
            peticion.jump_threshold = 5.0
            peticion.revolute_jump_threshold = math.radians(20)
            peticion.avoid_collisions = True
            peticion.path_constraints = goal.request.path_constraints
            peticion.max_velocity_scaling_factor = VELOCIDAD
            peticion.max_acceleration_scaling_factor = VELOCIDAD

            def calculado(futuro):
                nonlocal mejor_fraccion
                try:
                    resultado = futuro.result()
                    if resultado.error_code.val in (1, -1, -31):
                        mejor_fraccion = max(mejor_fraccion or 0., resultado.fraction)
                    if self.cancelado or self.cerrando:
                        terminar('Solicitud cancelada; no se ejecutó el plan.')
                    elif resultado.error_code.val == 1 and resultado.fraction >= 0.999999:
                        ejecutar_plan(1, resultado.solution)
                    elif resultado.error_code.val not in (1, -1, -31):
                        informar_error("Trayectoria cartesiana", resultado.error_code.val)
                    else:
                        if rutas:
                            self.get_logger().info('Recta incompleta; comprobando una ruta por puntos intermedios.')
                            plan_recto(rutas.pop(0))
                        elif permitir_curva and not vertical:
                            self.get_logger().info("Recta incompleta; buscando ruta curva con orientación restringida.")
                            plan_curvo()
                        else:
                            detalle = 'La subida/bajada debe ser recta; no se permite un desvío lateral.' if vertical else 'Activa Permitir ruta curva o elige un punto intermedio.'
                            terminar(f"Trayectoria cartesiana incompleta. Se calculó el {mejor_fraccion:.0%} de la ruta. {detalle}")
                except Exception as exc:
                    terminar(f"Error de trayectoria cartesiana: {exc}")

            self.cartesiano.call_async(peticion).add_done_callback(calculado)

        # Distingue la existencia de una postura de destino de la existencia
        # de una ruta hasta ella. La búsqueda usa la postura actual como semilla.
        consulta = GetPositionIK.Request()
        consulta.ik_request.group_name = GRUPO
        consulta.ik_request.ik_link_name = EEF
        consulta.ik_request.robot_state = goal.request.start_state
        consulta.ik_request.pose_stamped.header.frame_id = BASE
        consulta.ik_request.pose_stamped.pose = destino
        consulta.ik_request.avoid_collisions = True
        consulta.ik_request.timeout.sec = 1

        semillas = semillas_ik(inicial)

        def consultar_semilla():
            peticion = copy.deepcopy(consulta)
            semilla = semillas.pop(0)
            peticion.ik_request.robot_state.joint_state.name = list(semilla)
            peticion.ik_request.robot_state.joint_state.position = list(semilla.values())
            peticion.ik_request.timeout.sec = 0
            peticion.ik_request.timeout.nanosec = 400000000
            self.ik.call_async(peticion).add_done_callback(postura_calculada)

        def diagnosticar():
            # Solo diagnóstico: esta solución SIN filtro de colisión jamás se ejecuta.
            peticion = copy.deepcopy(consulta)
            peticion.ik_request.avoid_collisions = False

            def sin_filtro(futuro):
                try:
                    resultado = futuro.result()
                    if self.cancelado or self.cerrando:
                        terminar('Solicitud cancelada.')
                    elif resultado.error_code.val != 1:
                        detalle = " con los giros de muñeca probados" if giro_en_tramo else ""
                        if inclinacion_en_tramo:
                            detalle += " y con las inclinaciones probadas" if giro_en_tramo else " con las inclinaciones probadas"
                        terminar(f"No se encontró postura tras probar varias semillas{detalle}. "
                                 "El destino puede estar cerca del límite de alcance o de una singularidad.")
                    else:
                        validacion = GetStateValidity.Request()
                        validacion.robot_state = resultado.solution
                        validacion.group_name = GRUPO
                        self.validez.call_async(validacion).add_done_callback(colisiones)
                except Exception as exc:
                    terminar(f'No se pudo completar el diagnóstico de IK: {exc}')

            def colisiones(futuro):
                try:
                    resultado = futuro.result()
                    if self.cancelado or self.cerrando:
                        terminar('Solicitud cancelada.')
                    elif resultado.contacts:
                        pares = sorted({f'{c.contact_body_1} ↔ {c.contact_body_2}' for c in resultado.contacts})
                        terminar('La postura de diagnóstico está en colisión: ' + '; '.join(pares[:3]) + '. No se movió el brazo. Prueba más altura o separación.')
                    else:
                        terminar('La búsqueda con colisiones activadas no encontró solución. No se movió el brazo; prueba otra altura o un punto intermedio.')
                except Exception as exc:
                    terminar(f'No se pudo verificar la colisión: {exc}')

            self.ik.call_async(peticion).add_done_callback(sin_filtro)

        def postura_calculada(futuro):
            try:
                resultado = futuro.result()
                if self.cerrando or self.cancelado:
                    terminar("Solicitud cancelada; no se ejecutó el plan.")
                    return
                if resultado.error_code.val not in (1, -31):
                    informar_error("Cinemática inversa del destino", resultado.error_code.val)
                    return
                if resultado.error_code.val == 1:
                    solucion = dict(zip(resultado.solution.joint_state.name,
                                        resultado.solution.joint_state.position))
                    if not all(n in solucion and math.isfinite(solucion[n]) for n in JOINTS):
                        raise ValueError('La respuesta IK no contiene seis ángulos válidos.')
                    if not any(all(abs(s[n]-solucion[n]) < 0.001 for n in JOINTS) for s in candidatos):
                        candidatos.append(solucion)
                if semillas:
                    consultar_semilla()
                    return
                if not candidatos and orientaciones_pendientes:
                    q_destino = destino.orientation
                    q_destino.x, q_destino.y, q_destino.z, q_destino.w = orientaciones_pendientes.popleft()
                    consulta.ik_request.pose_stamped.pose = destino
                    semillas.extend(semillas_ik(inicial))
                    consultar_semilla()
                    return
                if not candidatos:
                    diagnosticar()
                    return
                if not preparar and permitir_curva:
                    rutas.extend(rutas_intermedias((t.x, t.y, t.z), destino))
                candidatos.sort(key=lambda s: sum((s[n]-inicial[n])**2 for n in JOINTS))
                seleccionar_postura()
                if preparar:
                    plan_curvo()
                else:
                    plan_recto()
            except Exception as exc:
                terminar(f"Error al calcular la postura de destino: {exc}")

        consultar_semilla()

    def mover_pinza(self, posicion, fuerza, al_terminar):
        """Abre o cierra la pinza sin bloquear; llama al_terminar((texto, exito))."""
        if self.ocupado:
            return
        if not self.pinza.server_is_ready():
            al_terminar(("La pinza no responde: falta gen3_lite_2f_gripper_controller.", False))
            return
        self.ocupado = True
        self.cancelado = False
        meta = GripperCommand.Goal()
        # El modelo ficticio abre al aumentar el ángulo. El driver físico
        # recibe la calibración medida, que aumenta al cerrar.
        meta.command.position = float(LIMITE_PINZA_SIMULADA - posicion if self.pinza_simulada else posicion)
        meta.command.max_effort = float(fuerza)

        def terminar(texto, exito):
            self.ocupado = False
            self.goal_handle = None
            al_terminar((texto, exito))

        def resultado(futuro):
            try:
                respuesta = futuro.result()
                r = respuesta.result
                if respuesta.status != GoalStatus.STATUS_SUCCEEDED:
                    terminar(f"La pinza no terminó la orden (estado {respuesta.status}).", False)
                elif r.stalled and not r.reached_goal:
                    terminar(f"Pinza frenada en {r.position:.3f}: está sujetando algo.", True)
                else:
                    terminar(f"Pinza en {r.position:.3f}.", True)
            except Exception as exc:
                terminar(f"Error de la pinza: {exc}", False)

        def aceptada(futuro):
            try:
                self.goal_handle = futuro.result()
                if self.goal_handle is None or not self.goal_handle.accepted:
                    terminar("El controlador rechazó la orden de la pinza.", False)
                    return
                if self.cerrando or self.cancelado:
                    self.goal_handle.cancel_goal_async()
                self.goal_handle.get_result_async().add_done_callback(resultado)
            except Exception as exc:
                terminar(f"Error de la pinza: {exc}", False)

        self.pinza.send_goal_async(meta).add_done_callback(aceptada)

    def listo(self):
        return (self.cliente.server_is_ready() and self.ejecutor.server_is_ready()
                and self.cartesiano.service_is_ready() and self.ik.service_is_ready()
                and self.validez.service_is_ready())

    def cancelar(self):
        self.cancelado = True
        if self.goal_handle is not None:
            self.goal_handle.cancel_goal_async()


class App:
    partida = None

    def __init__(self, root, brazo, tablero=None, reiniciar=None):
        self.root, self.brazo = root, brazo
        self.resultados = queue.Queue()
        self.en_movimiento = False
        self.espera = None
        self.tablero = tablero
        self.pasos_ciclo = deque()
        self.paso_ciclo = None
        self.ciclo_cancelado = False
        self.tablero_editable = None
        self.escena_incierta = False
        self.operacion_escena = None
        self.acm_ciclo = None
        self.boton_traslado = None
        self.boton_inclinacion = None
        root.title("Kinova Gen3 Lite — Mover a (x, y, z)")

        marco = ttk.Frame(root, padding=16)
        marco.grid()
        ttk.Label(marco, text="Coordenada del efector en metros",
                  font=("", 11, "bold")).grid(row=0, column=0, columnspan=4, pady=(0, 10))

        self.casillas = {}
        for i, (eje, inicial, etiqueta) in enumerate((
                ("x", 0.25, "X · Adelante/atrás"),
                ("y", 0.30, "Y · Altura"),
                ("z", 0.0, "Z · Izquierda/derecha"))):
            fila = i + 1
            ttk.Label(marco, text=f"{etiqueta}:").grid(row=fila, column=0, sticky="e", padx=(0, 6))
            tk.Button(marco, text="−", width=2,
                      command=lambda e=eje: self.ajustar(e, -1)).grid(row=fila, column=1)
            entrada = ttk.Entry(marco, width=10, justify="right")
            entrada.insert(0, f"{inicial:.2f}")
            entrada.grid(row=fila, column=2, padx=4, pady=3)
            entrada.bind("<Return>", lambda _evento: self.mover())
            tk.Button(marco, text="+", width=2,
                      command=lambda e=eje: self.ajustar(e, +1)).grid(row=fila, column=3)
            self.casillas[eje] = entrada

        ttk.Label(marco, text=f"+ / − suman o restan {PASO * 100:.0f} cm",
                  foreground="gray").grid(row=4, column=0, columnspan=4, pady=(4, 0))

        self.boton = tk.Button(marco, text="Mover", bg="#1565c0", fg="white",
                               font=("", 10, "bold"), width=16, command=self.mover)
        self.boton.grid(row=5, column=0, columnspan=4, pady=12)

        self.preparar = ttk.Button(marco, text="Preparar pinza hacia abajo",
                                  command=lambda: self.mover(preparar=True))
        self.preparar.grid(row=6, column=0, columnspan=4)
        pinza = ttk.Frame(marco)
        pinza.grid(row=7, column=0, columnspan=4, pady=(8, 0))
        ttk.Button(pinza, text="Abrir pinza", command=lambda: self.pinza(abrir=True)).grid(row=0, column=0, padx=4)
        ttk.Button(pinza, text="Cerrar pinza", command=lambda: self.pinza(abrir=False)).grid(row=0, column=1, padx=4)
        self.permitir_curva = tk.BooleanVar(value=True)
        ttk.Checkbutton(marco, text="Permitir ruta curva si falla la recta",
                        variable=self.permitir_curva).grid(row=8, column=0, columnspan=4)
        self.permitir_giro = tk.BooleanVar(value=False)
        if brazo.pinza_simulada:
            self.control_giro = ttk.Checkbutton(marco, text="Permitir giro de pinza hacia abajo",
                                               variable=self.permitir_giro)
            self.control_giro.grid(row=9, column=0, columnspan=4)
            self.boton_inclinacion = ttk.Button(
                marco, text="Mover XYZ con inclinación",
                command=lambda: self.mover(preparar=True, permitir_inclinacion=True))
            self.boton_inclinacion.grid(row=10, column=0, columnspan=4, pady=(4, 0))
        self.estado = ttk.Label(marco, text="Gen3 Lite: preparar también se mueve al XYZ indicado. XYZ es el montaje de la pinza, no las puntas.", foreground="gray", wraplength=320)
        self.estado.grid(row=11, column=0, columnspan=4)
        if tablero is not None:
            from brazo_kinova.control.agarre import cargar_agarre
            from brazo_kinova.control.conversion import cargar_base
            from brazo_kinova.simulacion.tablero_editable import TableroEditable

            self.base_tablero = cargar_base()
            self.agarre = cargar_agarre()
            # Retirada lateral provisional para la simulación. El punto seguro
            # del ciclo físico se conserva en agarre.json.
            borde = tablero["centro_y_m"] - tablero["ancho_tablero_m"]/2
            self.agarre["posicion_segura_base_m"] = {"x": 0.20, "y": borde - 0.03, "z": 0.30}
            self.tablero_editable = TableroEditable(brazo, tablero, EEF)
            panel_tablero = ttk.Frame(root, padding=(0, 16, 16, 16))
            panel_tablero.grid(row=0, column=1, sticky="n")
            self.crear_editor_piezas(panel_tablero)
            controles = ttk.LabelFrame(panel_tablero, text="Traslado sobre el tablero virtual", padding=8)
            controles.grid(row=1, column=0, pady=(10, 0), sticky="ew")
            ttk.Label(controles, text="Origen").grid(row=0, column=0)
            ttk.Label(controles, text="Destino").grid(row=0, column=2)
            self.origen = ttk.Entry(controles, width=5, justify="center")
            self.destino = ttk.Entry(controles, width=5, justify="center")
            for entrada, casilla, columna in ((self.origen, "e4", 1), (self.destino, "e5", 3)):
                entrada.insert(0, casilla)
                entrada.grid(row=0, column=columna, padx=4)
            self.permitir_inclinacion_ciclo = tk.BooleanVar(value=False)
            if brazo.pinza_simulada:
                self.control_inclinacion_ciclo = ttk.Checkbutton(
                    controles, text="Permitir inclinación en el traslado",
                    variable=self.permitir_inclinacion_ciclo)
                self.control_inclinacion_ciclo.grid(row=2, column=0, columnspan=4)
            self.boton_traslado = ttk.Button(controles, text="Mover entre casillas",
                                             command=self.mover_entre_casillas)
            self.boton_traslado.grid(row=3, column=0, columnspan=4, pady=(6, 0))
            self.bloquear(True)
            self.estado.config(text="Cargando piezas en MoveIt…", foreground="#1565c0")
            self.esperar_escena(self.tablero_editable.cargar, self.iniciar_tablero, reintentos=2)
        if reiniciar is not None:
            ttk.Button(marco, text="Reiniciar simulación", command=reiniciar).grid(
                row=13, column=0, columnspan=4, pady=(10, 0))
        self.root.after(100, self.recibir)

    def recibir(self):
        while not self.resultados.empty():
            resultado = self.resultados.get_nowait()
            if callable(resultado):
                resultado()
            else:
                self.terminado(resultado)
        if self.partida and self.partida.estado == "motor":
            self.partida.actualizar()
            if self.partida.estado == "colocar":
                self.mover_entre_casillas(self.partida.ultima_jugada)
            elif self.partida.estado == "error":
                self.detener_partida("Falló Stockfish.")
        self.root.after(100, self.recibir)

    def detener_partida(self, mensaje):
        self.partida.estado = "detenida"
        self.bloquear(False)
        self.estado.config(text=mensaje + " Reinicia la simulación.", foreground="#c62828")

    @property
    def pieza_en_pinza(self):
        return self.tablero_editable is not None and self.tablero_editable.en_pinza is not None

    def crear_editor_piezas(self, panel):
        from brazo_kinova.simulacion.escena_virtual import COLORES, PIEZAS

        editor = ttk.LabelFrame(panel, text="Piezas del tablero", padding=8)
        editor.grid(row=0, column=0, sticky="ew")
        self.inventario = ttk.Treeview(editor, columns=("casilla", "tipo", "color"),
                                      show="headings", height=5, selectmode="browse")
        for columna, ancho in (("casilla", 57), ("tipo", 83), ("color", 70)):
            self.inventario.heading(columna, text=columna.capitalize())
            self.inventario.column(columna, width=ancho, anchor="center")
        self.inventario.grid(row=0, column=0, columnspan=3, sticky="ew")
        scroll = ttk.Scrollbar(editor, orient="vertical", command=self.inventario.yview)
        scroll.grid(row=0, column=3, sticky="ns")
        self.inventario.configure(yscrollcommand=scroll.set)
        self.inventario.bind("<<TreeviewSelect>>", self.seleccionar_pieza)

        casillas = tuple(f"{col}{fila}" for fila in range(1, 9) for col in "abcdefgh")
        self.casilla_editor = ttk.Combobox(editor, values=casillas, state="readonly", width=4)
        self.tipo_pieza = ttk.Combobox(editor, values=tuple(PIEZAS), state="readonly", width=8)
        self.color_pieza = ttk.Combobox(editor, values=tuple(COLORES), state="readonly", width=8)
        for columna, (campo, inicial) in enumerate(((self.casilla_editor, "e4"),
                                                    (self.tipo_pieza, "Rey"), (self.color_pieza, "Blanca"))):
            campo.set(inicial)
            campo.grid(row=1, column=columna, pady=5, padx=2)
        self.boton_editar = ttk.Button(editor, text="Añadir o actualizar", command=self.editar_pieza)
        self.boton_editar.grid(row=2, column=0, columnspan=2, padx=2)
        self.boton_quitar = ttk.Button(editor, text="Quitar", command=lambda: self.editar_pieza(quitar=True))
        self.boton_quitar.grid(row=2, column=2, padx=2)

    def seleccionar_pieza(self, _evento):
        seleccion = self.inventario.selection()
        if seleccion and not self.en_movimiento and not self.pieza_en_pinza and not self.escena_incierta:
            casilla = seleccion[0]
            pieza = self.tablero_editable.piezas[casilla]
            self.casilla_editor.set(casilla)
            self.tipo_pieza.set(pieza.tipo)
            self.color_pieza.set(pieza.color)

    def iniciar_tablero(self, _respuesta):
        self.refrescar_tablero()
        self.bloquear(False)
        if self.partida:
            self.partida.iniciar(self.tablero_editable)
            self.bloquear(False)
            self.estado.config(text=self.partida.mensaje, foreground="#2e7d32")
            return
        self.estado.config(text="Tablero listo. Elige dos casillas o edita las piezas.", foreground="#2e7d32")

    def refrescar_tablero(self):
        tablero = self.tablero_editable
        tablero.publicar(self.agarre["agarre_y"])
        self.inventario.delete(*self.inventario.get_children())
        for casilla, pieza in sorted(tablero.piezas.items()):
            self.inventario.insert("", "end", iid=casilla, values=(casilla, pieza.tipo, pieza.color))

    def editar_pieza(self, quitar=False):
        if self.partida or self.en_movimiento or self.escena_incierta or self.pieza_en_pinza:
            return
        tablero = self.tablero_editable
        casilla = self.casilla_editor.get()
        pieza = tablero.piezas.get(casilla)
        if quitar and pieza is None:
            self.estado.config(text=f"No hay pieza en {casilla}.", foreground="#c62828")
            return
        if not quitar:
            pieza = tablero.nueva_pieza(casilla, self.tipo_pieza.get(), self.color_pieza.get())

        def aplicar():
            if quitar:
                return tablero.quitar(pieza)
            return tablero.cambiar(mundo=[tablero.objeto(casilla, pieza)])

        def confirmar(_respuesta):
            if quitar:
                del tablero.piezas[casilla]
                tablero.borradas.add(pieza.id)
            else:
                tablero.piezas[casilla] = pieza
            self.refrescar_tablero()
            self.bloquear(False)
            texto = f"{casilla} quedó libre." if quitar else f"{pieza.tipo} {pieza.color.lower()} en {casilla}."
            self.estado.config(text=texto, foreground="#2e7d32")

        self.bloquear(True)
        self.esperar_escena(aplicar, confirmar)

    def esperar_escena(self, solicitar, confirmar, *, reintentos=0):
        # Los servicios ROS se completan fuera del hilo de Tk.
        token = object()
        self.operacion_escena = token
        alarma = self.root.after(8000, lambda: finalizar(None))

        def finalizar(futuro):
            if self.operacion_escena is not token:
                return
            self.operacion_escena = None
            self.root.after_cancel(alarma)
            # Solo la carga inicial con IDs fijos es repetible sin mover el brazo.
            if futuro is None and reintentos:
                self.esperar_escena(solicitar, confirmar, reintentos=reintentos - 1)
                return
            try:
                respuesta = futuro.result() if futuro is not None else None
                if respuesta is None or not getattr(respuesta, "success", True):
                    raise RuntimeError("MoveIt no confirmó el cambio de escena.")
            except Exception as error:
                self.escena_incierta = True
                self.pasos_ciclo.clear()
                self.bloquear(False)
                self.estado.config(text=f"{error} Pulsa Reiniciar simulación.", foreground="#c62828")
                return
            confirmar(respuesta)

        try:
            solicitar().add_done_callback(lambda futuro: self.resultados.put(lambda: finalizar(futuro)))
        except Exception:
            finalizar(None)

    def ajustar(self, eje, signo):
        """Cambia la casilla un paso. El brazo se mueve al pulsar Mover."""
        try:
            valor = float(self.casillas[eje].get())
        except ValueError:
            valor = 0.0
        self.casillas[eje].delete(0, tk.END)
        self.casillas[eje].insert(0, f"{valor + signo * PASO:.2f}")

    def mover(self, preparar=False, permitir_inclinacion=False):
        if self.partida or self.en_movimiento or self.escena_incierta or self.pieza_en_pinza:
            return
        try:
            x, y, z = (float(self.casillas[eje].get()) for eje in "xyz")
            if not all(map(math.isfinite, (x, y, z))):
                raise ValueError
        except ValueError:
            self.estado.config(text="Escribe números con punto decimal (0.45).",
                               foreground="#c62828")
            return
        if not self.brazo.listo():
            self.estado.config(text="MoveIt no responde. Lanza bash brazo_kinova/simular_brazo.sh",
                               foreground="#c62828")
            return
        modo = " con inclinación" if permitir_inclinacion else ""
        self.enviar_movimiento((x, z, y), f"Moviendo{modo} a ({x}, {y}, {z})…", preparar,
                               self.permitir_curva.get(), permitir_inclinacion=permitir_inclinacion)

    def mover_entre_casillas(self, respuesta=None):
        from brazo_kinova.control.agarre import secuencia

        if self.en_movimiento or self.escena_incierta or self.pieza_en_pinza:
            return
        if self.partida and self.partida.estado != ("colocar" if respuesta else "jugador"):
            return
        origen = self.origen.get().strip().lower()
        destino = self.destino.get().strip().lower()
        tablero = self.tablero_editable
        try:
            captura = None
            if self.partida:
                if not self.brazo.pinza_simulada or not self.brazo.listo() or not self.brazo.pinza.server_is_ready():
                    raise ValueError("El simulador no está listo.")
                origen, destino, captura = self.partida.preparar(tablero, respuesta or origen + destino)
            pasos = secuencia(origen, destino, {}, self.base_tablero, self.agarre)
            pieza = tablero.piezas.get(origen)
            if pieza is None:
                raise ValueError(f"No hay pieza en {origen}.")
            ocupante = tablero.piezas.get(destino)
            if ocupante is not None and captura != destino:
                raise ValueError(f"{destino} está ocupada: {ocupante.tipo} {ocupante.color.lower()}.")
        except ValueError as error:
            if self.partida and self.partida.estado != "jugador":
                self.detener_partida(str(error))
            else:
                self.estado.config(text=str(error), foreground="#c62828")
            return
        if not self.partida and not self.brazo.listo():
            self.estado.config(text="MoveIt todavía no está listo.", foreground="#c62828")
            return

        if not self.partida and not self.brazo.pinza.server_is_ready():
            self.estado.config(text="El controlador de la pinza todavía no está listo.",
                               foreground="#c62828")
            return

        self.ciclo_cancelado = False
        self.giro_ciclo = self.permitir_giro.get()
        self.inclinacion_ciclo = self.permitir_inclinacion_ciclo.get()
        if self.inclinacion_ciclo:
            altura_segura = self.agarre["posicion_segura_base_m"]["z"]
            centro = (self.tablero["centro_x_m"], self.tablero["centro_y_m"], altura_segura)
            pasos.insert(-1, ("h", "retirarse por encima del centro del tablero", "preparar", centro))
        self.origen_ciclo, self.destino_ciclo, self.pieza_ciclo = origen, destino, pieza
        self.pasos_ciclo.extend(pasos)
        if captura:
            victima = tablero.piezas[captura]

            def retirada(_respuesta):
                del tablero.piezas[captura]
                tablero.borradas.add(victima.id)
                self.refrescar_tablero()
                self.enviar_paso()

            self.bloquear(True)
            self.esperar_escena(lambda: tablero.quitar(victima), retirada)
        else:
            self.enviar_paso()

    def habilitar_contacto(self):
        from brazo_kinova.simulacion.tablero_editable import permitir_contacto

        tablero = self.tablero_editable

        def aplicar(respuesta):
            self.acm_ciclo = respuesta.scene.allowed_collision_matrix
            matriz = permitir_contacto(self.acm_ciclo, self.pieza_ciclo.objeto_id)
            self.esperar_escena(lambda: tablero.cambiar(matriz=matriz),
                                lambda _: self.enviar_paso())

        self.esperar_escena(tablero.leer_matriz, aplicar)

    def adjuntar_pieza(self, continuar):
        tablero = self.tablero_editable
        pieza = self.pieza_ciclo

        def confirmar(_respuesta):
            del tablero.piezas[self.origen_ciclo]
            tablero.en_pinza = pieza
            self.refrescar_tablero()
            continuar()

        self.esperar_escena(lambda: tablero.adjuntar(pieza, self.agarre["agarre_y"]), confirmar)

    def depositar_pieza(self, continuar):
        tablero = self.tablero_editable
        pieza, destino = self.pieza_ciclo, self.destino_ciclo

        def confirmar(_respuesta):
            tablero.en_pinza = None
            tablero.piezas[destino] = pieza
            self.refrescar_tablero()
            continuar()

        def colocar(_respuesta):
            self.esperar_escena(lambda: tablero.cambiar(mundo=[tablero.objeto(destino, pieza)]), confirmar)

        self.esperar_escena(lambda: tablero.separar(pieza), colocar)

    def restaurar_contacto(self, continuar):
        matriz, self.acm_ciclo = self.acm_ciclo, None
        if matriz is None:
            continuar()
            return
        self.esperar_escena(lambda: self.tablero_editable.cambiar(matriz=matriz), lambda _: continuar())

    def enviar_paso(self):
        self.paso_ciclo = self.pasos_ciclo.popleft()
        letra, texto, tipo, valor = self.paso_ciclo
        mensaje = f"{letra}) {texto}…"
        if tipo == "pinza":
            abrir = valor == "abrir"
            self.bloquear(True)
            self.estado.config(text=mensaje, foreground="#1565c0")
            posicion = self.agarre["pinza_abierta" if abrir else "pinza_cerrada"]
            fuerza = self.agarre["fuerza_abrir" if abrir else "fuerza_cerrar"]
            self.brazo.mover_pinza(posicion, fuerza, self.resultados.put)
            self.espera = self.root.after(ESPERA_MAX * 1000, self.sin_respuesta)
        else:
            # Con la pieza ya depositada y la pinza arriba, la retirada puede
            # recuperar la postura vertical sin conservar el ángulo de colocación.
            retirada = self.inclinacion_ciclo and letra == "h" and (tipo == "preparar" or not self.pasos_ciclo)
            self.enviar_movimiento(valor, mensaje, preparar=(tipo == "preparar" or retirada),
                                   permitir_curva=(letra in ("e", "h")),
                                   permitir_giro=self.giro_ciclo and not retirada,
                                   permitir_inclinacion=self.inclinacion_ciclo and not retirada)

    def bloquear(self, activo):
        self.en_movimiento = activo
        bloqueado = activo or self.escena_incierta or self.pieza_en_pinza
        estado = "disabled" if bloqueado else "normal"
        traslado = estado
        if self.partida:
            if self.partida.estado != "jugador":
                traslado = "disabled"
            estado = "disabled"
            bloqueado = True
        self.boton.config(state=estado)
        self.preparar.config(state=estado)
        if self.boton_inclinacion is not None:
            self.boton_inclinacion.config(state=estado)
        if self.boton_traslado is not None:
            self.boton_traslado.config(state=traslado)
            for boton in (self.boton_editar, self.boton_quitar):
                boton.config(state=estado)
            for selector in (self.casilla_editor, self.tipo_pieza, self.color_pieza):
                selector.config(state="disabled" if bloqueado else "readonly")

    def enviar_movimiento(self, punto, mensaje, preparar=False, permitir_curva=False,
                          permitir_giro=None, permitir_inclinacion=False):
        self.bloquear(True)
        self.estado.config(text=mensaje, foreground="#1565c0")
        # Una cola evita manipular Tkinter desde el hilo de ROS.
        if permitir_giro is None:
            permitir_giro = self.permitir_giro.get()
        self.brazo.mover(*punto, self.resultados.put, preparar=preparar,
                         permitir_curva=permitir_curva, permitir_giro=permitir_giro,
                         permitir_inclinacion=permitir_inclinacion)
        self.espera = self.root.after(ESPERA_MAX * 1000, self.sin_respuesta)

    def pinza(self, abrir):
        """Abre o cierra la pinza; mientras tanto no se aceptan otras órdenes."""
        if self.partida or self.en_movimiento or self.escena_incierta or self.pieza_en_pinza:
            return
        self.bloquear(True)
        self.estado.config(text="Abriendo pinza…" if abrir else "Cerrando pinza…", foreground="#1565c0")
        self.brazo.mover_pinza(PINZA_ABIERTA if abrir else PINZA_CERRADA,
                               FUERZA_ABRIR if abrir else FUERZA_CERRAR, self.resultados.put)
        self.espera = self.root.after(ESPERA_MAX * 1000, self.sin_respuesta)

    def sin_respuesta(self):
        self.ciclo_cancelado = self.paso_ciclo is not None
        self.pasos_ciclo.clear()
        self.brazo.cancelar()
        self.estado.config(text="Tiempo agotado: cancelación solicitada; esperando confirmación. No se enviarán otras órdenes.",
                           foreground="#c62828")

    def terminado(self, codigo):
        if self.espera is not None:
            self.root.after_cancel(self.espera)
            self.espera = None
        paso, self.paso_ciclo = self.paso_ciclo, None
        if paso is not None:
            letra, texto, tipo, _ = paso
            exito = codigo[1] if isinstance(codigo, tuple) else codigo == 1

            def continuar():
                if exito and self.pasos_ciclo and not self.ciclo_cancelado:
                    self.enviar_paso()
                    return
                self.pasos_ciclo.clear()
                if exito and not self.ciclo_cancelado:
                    mensaje = f"Pieza en {self.destino_ciclo}. Brazo fuera del tablero."
                    color = "#2e7d32"
                else:
                    detalle = codigo[0] if isinstance(codigo, tuple) else MENSAJES.get(codigo, str(codigo))
                    if self.ciclo_cancelado:
                        detalle = "Se agotó el tiempo; se solicitó cancelar."
                    mensaje = (f"{self.origen_ciclo} → {self.destino_ciclo} · "
                               f"Ciclo detenido en {letra}) {texto}. {detalle}")
                    if self.pieza_en_pinza:
                        mensaje += " La pieza sigue en la pinza. Pulsa Reiniciar simulación."
                    color = "#c62828"

                def finalizar():
                    if self.partida:
                        if not exito or self.ciclo_cancelado:
                            self.detener_partida(mensaje)
                            return
                        try:
                            self.partida.confirmar(self.tablero_editable)
                        except ValueError as error:
                            self.detener_partida(str(error))
                            return
                        self.bloquear(False)
                        self.estado.config(text=self.partida.mensaje, foreground=color)
                        return
                    self.bloquear(False)
                    self.estado.config(text=mensaje, foreground=color)

                self.restaurar_contacto(finalizar)

            if exito and letra == "c":
                self.adjuntar_pieza(continuar)
            elif exito and letra == "g":
                self.depositar_pieza(continuar)
            elif exito and not self.ciclo_cancelado and letra == "a" and tipo == "pinza":
                self.habilitar_contacto()
            elif exito and letra == "h":
                self.restaurar_contacto(continuar)
            else:
                continuar()
            return
        self.bloquear(False)
        if isinstance(codigo, tuple):   # (texto, éxito) de la pinza
            texto, exito = codigo
            self.estado.config(text=texto, foreground="#2e7d32" if exito else "#c62828")
            return
        if isinstance(codigo, str):
            self.estado.config(text=codigo, foreground="#c62828")
            return
        if codigo is None:
            self.estado.config(text="MoveIt rechazó la orden.", foreground="#c62828")
            return
        mensaje = MENSAJES.get(codigo, f"MoveIt devolvió el código {codigo}.")
        self.estado.config(text=mensaje, foreground="#2e7d32" if codigo == 1 else "#c62828")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simulado", action="store_true",
                        help="Usa la convención angular de la pinza ficticia")
    parser.add_argument("--tablero-virtual", action="store_true",
                        help="Habilita el traslado entre casillas en hardware ficticio")
    parser.add_argument("--reinicio-gestionado", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--stockfish", help="Ejecutable UCI para el lanzador ficticio de WSL")
    args = parser.parse_args()
    if args.stockfish and not (args.simulado and args.tablero_virtual and
                               os.environ.get("KINOVA_FICTICIO") == "1" and
                               os.environ.get("ROS_LOCALHOST_ONLY") == "1"):
        parser.error("Usa simular_brazo_wsl.sh --stockfish RUTA con tablero y hardware ficticio.")
    if (args.reinicio_gestionado or args.tablero_virtual) and not args.simulado:
        parser.error("El tablero virtual y el reinicio gestionado requieren --simulado.")
    tablero = None
    if args.tablero_virtual:
        from brazo_kinova.simulacion.escena_virtual import CONFIG, cargar_config

        tablero = cargar_config(CONFIG)
        if args.stockfish:
            from brazo_kinova.simulacion.partida import PartidaSimulada, iniciales
            tablero["piezas_editables"] = iniciales()
    # Ctrl + C lo gestiona la ventana (cerrándola); el manejador de rclpy solo
    # apagaría ROS y dejaría la ventana abierta y sin respuesta.
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    brazo = Brazo(pinza_simulada=args.simulado)
    # Hay que poder parar el executor antes de destruir el nodo, o rclpy
    # aborta el proceso al salir ("terminate called without an active exception").
    executor = SingleThreadedExecutor()
    executor.add_node(brazo)
    hilo = threading.Thread(target=executor.spin, daemon=True)
    hilo.start()
    salida = 0
    partida = None
    try:
        root = tk.Tk()

        def reiniciar():
            nonlocal salida
            salida = CODIGO_REINICIO_SIMULACION
            root.destroy()

        app = App(root, brazo, tablero, reiniciar=reiniciar if args.reinicio_gestionado else None)
        if args.stockfish:
            # Agarrar más arriba evita rozar la hilera contigua al cerrar.
            app.agarre["agarre_y"] = app.agarre["colocacion_y"] = 0.145
            brazo.agarre_diagonal = True
            app.permitir_giro.set(True)
            app.permitir_inclinacion_ciclo.set(True)
            app.partida = partida = PartidaSimulada(args.stockfish)
        root.protocol("WM_DELETE_WINDOW", root.destroy)   # la X cierra el programa
        # Ctrl + C y Ctrl + Z (en la terminal o en la ventana) cierran la
        # interfaz, igual que la X. Ctrl + Z normalmente solo pausa el
        # proceso y deja la ventana congelada; aquí se reemplaza por cerrar.
        signal.signal(signal.SIGINT, lambda *_: root.destroy())
        signal.signal(signal.SIGTSTP, lambda *_: root.destroy())
        root.bind_all("<Control-z>", lambda _evento: root.destroy())
        root.bind_all("<Control-Z>", lambda _evento: root.destroy())

        # Python solo atiende señales cuando corre código Python; mientras Tk
        # espera eventos no lo hace, así que se le da un turno cada 200 ms.
        def latido():
            root.after(200, latido)
        latido()
        root.mainloop()
    finally:
        if partida:
            partida.cerrar()
        brazo.cerrando = True
        brazo.cancelar()
        executor.shutdown()
        hilo.join(timeout=2.0)
        brazo.destroy_node()
        rclpy.shutdown()
    return salida


if __name__ == "__main__":
    raise SystemExit(main())
