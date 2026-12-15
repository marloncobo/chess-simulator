"""Ejecutar con Python de ROS Humble; se omiten sin las dependencias ROS."""
import math
import queue
import tempfile
from pathlib import Path
import unittest
import time
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock

from brazo_kinova.rutas import KINOVA

try:
    import rclpy
    from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint
    import tf2_ros
    from moveit_msgs.action import ExecuteTrajectory
    from moveit_msgs.srv import GetPositionIK, GetCartesianPath
    from moveit_msgs.srv import GetStateValidity
    from moveit_msgs.msg import ContactInformation
except ImportError:
    ROS = False
else:
    ROS = True
    from brazo_kinova.control import mover_xyz as modulo


@unittest.skipUnless(ROS, "Requiere entorno ROS Humble")
class TrayectoriaTest(unittest.TestCase):
    def test_semillas_no_superan_limites_del_lite(self):
        inicial = {n: 2.5 for n in modulo.JOINTS}
        semillas = modulo.semillas_ik(inicial)
        self.assertGreater(len(semillas), 1)
        self.assertLessEqual(len(semillas), 6)
        for s in semillas:
            self.assertTrue(all(abs(s[n]) <= limite for n, limite in zip(modulo.JOINTS, modulo.LIMITES_LITE)))
        self.assertEqual(inicial, {n: 2.5 for n in modulo.JOINTS})

    def test_puntos_intermedios_conservan_destino_y_no_desvian_vertical(self):
        destino = modulo.Pose()
        destino.position.x, destino.position.y, destino.position.z = .09, .20, .18
        destino.orientation = modulo.orientacion_abajo().orientation
        rutas = modulo.rutas_intermedias((.09, -.20, .18), destino)
        self.assertEqual(len(rutas), 3)
        self.assertTrue(all(r[-1] == destino for r in rutas))
        self.assertTrue(all(p.orientation == destino.orientation for r in rutas for p in r))
        self.assertEqual(modulo.rutas_intermedias((.09, .20, .30), destino), [])

    def test_gui_y_altura_se_convierte_a_z_ros(self):
        app = modulo.App.__new__(modulo.App)
        app.en_movimiento = app.escena_incierta = False
        app.tablero_editable = None
        app.boton_traslado = app.boton_inclinacion = None
        app.casillas = {eje: Mock() for eje in 'xyz'}
        for eje, valor in zip('xyz', ('0.25', '0.30', '-0.10')):
            app.casillas[eje].get.return_value = valor
        app.brazo = Mock()
        app.brazo.listo.return_value = True
        app.boton, app.preparar, app.estado, app.root = Mock(), Mock(), Mock(), Mock()
        app.resultados = queue.Queue()
        app.permitir_curva = Mock()
        app.permitir_curva.get.return_value = False
        app.permitir_giro = Mock()
        app.permitir_giro.get.return_value = False
        app.mover(preparar=True)
        llamada = app.brazo.mover.call_args
        self.assertEqual(llamada.args[:3], (.25, -.10, .30))
        self.assertTrue(llamada.kwargs['preparar'])

    def trayectoria(self, valores):
        t = JointTrajectory()
        t.joint_names = modulo.JOINTS
        for valor in valores:
            p = JointTrajectoryPoint()
            p.positions = [float(valor)] + [0.0] * 5
            t.points.append(p)
        return t

    def test_detecta_vuelta_completa_sin_envolver_angulos(self):
        inicial = dict.fromkeys(modulo.JOINTS, 0.0)
        recorrido = modulo.recorrido_articular(self.trayectoria([0, math.pi, 2*math.pi]), inicial)
        self.assertAlmostEqual(recorrido, 2*math.pi)
        self.assertGreater(recorrido, modulo.MAX_RECORRIDO_JOINT)

    def test_detecta_ida_y_vuelta_aunque_destino_sea_cercano(self):
        inicial = dict.fromkeys(modulo.JOINTS, 0.0)
        self.assertAlmostEqual(modulo.recorrido_articular(self.trayectoria([0, 2, 0]), inicial), 4)

    def test_acepta_desplazamiento_pequeno(self):
        inicial = dict.fromkeys(modulo.JOINTS, 0.0)
        self.assertLess(modulo.recorrido_articular(self.trayectoria([0, .05, .1]), inicial), .2)

    def test_rechaza_nan_y_trayectoria_vacia(self):
        for valores in ([], [float('nan')]):
            with self.assertRaises(ValueError):
                modulo.recorrido_articular(self.trayectoria(valores), dict.fromkeys(modulo.JOINTS, 0.0))

    def test_rotacion_invierte_z_del_efector(self):
        q = modulo.orientacion_abajo().orientation
        z_rotado = (2*(q.x*q.z+q.w*q.y), 2*(q.y*q.z-q.w*q.x), 1-2*(q.x*q.x+q.y*q.y))
        self.assertEqual(z_rotado, (0.0, 0.0, -1.0))

    def test_grupo_y_lanzadores_corresponden_a_gen3_lite(self):
        self.assertEqual(modulo.GRUPO, 'arm')
        self.assertEqual(modulo.EEF, 'end_effector_link')
        lanzador = (KINOVA/'simular_brazo_wsl.sh').read_text(encoding='utf-8')
        self.assertIn('CONFIG=kinova_gen3_lite_moveit_config', lanzador)
        self.assertIn('kortex_bringup gen3_lite.launch.py', lanzador)
        self.assertNotIn('robotiq_2f_85_moveit_config', lanzador)


@unittest.skipUnless(ROS, "Requiere entorno ROS Humble")
class SolicitudTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rclpy.init()

    @classmethod
    def tearDownClass(cls):
        rclpy.shutdown()

    def listo(self, resultado):
        futuro = Future()
        futuro.set_result(resultado)
        return futuro

    def setUp(self):
        self.node = modulo.Brazo()
        self.node.cliente.destroy()
        self.node.ejecutor.destroy()
        self.node.destroy_client(self.node.ik)
        self.node.destroy_client(self.node.cartesiano)
        self.node.destroy_client(self.node.validez)
        self.node.posiciones = dict.fromkeys(modulo.JOINTS, 0.0)
        self.node.ultima_lectura = time.monotonic()
        self.node.tf = Mock()
        self.node.tf.lookup_transform.return_value = SimpleNamespace(
            transform=SimpleNamespace(rotation=modulo.orientacion_abajo().orientation,
                                      translation=SimpleNamespace(x=.25, y=0., z=.35)))
        self.node.ik = Mock()
        self.node.cartesiano = Mock()
        self.node.validez = Mock()
        self.node.cliente = Mock()
        self.node.ejecutor = Mock()
        self.node.cliente.send_goal_async.return_value = Future()
        ik = GetPositionIK.Response()
        ik.error_code.val = 1
        ik.solution.joint_state.name = modulo.JOINTS
        ik.solution.joint_state.position = [0.0]*6
        self.node.ik.call_async.return_value = self.listo(ik)
        parcial = GetCartesianPath.Response()
        parcial.error_code.val = 1
        parcial.fraction = .25
        self.node.cartesiano.call_async.return_value = self.listo(parcial)
        self.resultados = []

    def tearDown(self):
        self.node.listener.unregister()
        self.node.destroy_node()

    def test_parcial_no_ejecuta_si_curva_desactivada(self):
        self.node.mover(.35, 0., .35, self.resultados.append, permitir_curva=False)
        self.node.ejecutor.send_goal_async.assert_not_called()
        self.node.cliente.send_goal_async.assert_not_called()
        self.assertIn('25%', self.resultados[0])

    def test_alternativa_conserva_orientacion_y_solo_planifica(self):
        self.node.mover(.35, 0., .35, self.resultados.append)
        goal = self.node.cliente.send_goal_async.call_args.args[0]
        self.assertTrue(goal.planning_options.plan_only)
        self.assertEqual(len(goal.request.goal_constraints[0].joint_constraints), 6)
        self.assertEqual(goal.request.path_constraints.orientation_constraints[0].link_name, modulo.EEF)
        self.node.ejecutor.send_goal_async.assert_not_called()

    def test_plan_invalido_informa_orientacion_y_el_porcentaje_cartesiano(self):
        resultado = modulo.MoveGroup.Result()
        resultado.error_code.val = -2
        meta = Mock(accepted=True)
        futuro = Future()
        meta.get_result_async.return_value = futuro
        self.node.cliente.send_goal_async.return_value = self.listo(meta)
        self.node.create_timer = Mock()
        self.node.destroy_timer = Mock()
        self.node.mover(.35, 0., .35, self.resultados.append)
        futuro.set_result(SimpleNamespace(result=resultado))

        entrada = modulo.Log()
        entrada.stamp = self.node.get_clock().now().to_msg()
        entrada.name = 'moveit_kinematic_constraints.kinematic_constraints'
        entrada.msg = "Orientation constraint violated for link 'end_effector_link'."
        self.node.leer_diagnostico_moveit(entrada)
        self.node.create_timer.call_args.args[1]()

        mensaje = self.resultados[0]
        self.assertIn("Planificación de la ruta curva (INVALID_MOTION_PLAN, -2)", mensaje)
        self.assertIn("tolerancia de orientación", mensaje)
        self.assertIn("25%", mensaje)
        self.assertIn("No se ejecutó este tramo", mensaje)
        self.node.ejecutor.send_goal_async.assert_not_called()

    def test_registro_lee_solo_el_tramo_actual(self):
        with tempfile.TemporaryDirectory() as directorio:
            archivo = Path(directorio) / "move_group_test.log"
            previo = b"[INFO] [0] [moveit.constraints]: Found a contact between fingers.\n"
            actual = b"[WARN] [1] [moveit.controller]: waitForExecution timed out\n"
            archivo.write_bytes(previo + actual)
            self.assertEqual(modulo.motivos_del_registro((archivo, len(previo))), {"tiempo_controlador"})

    def test_codigos_genericos_no_inventan_la_causa(self):
        generico = modulo.error_moveit("Planificación de la ruta curva", -2)
        self.assertIn("INVALID_MOTION_PLAN", generico)
        self.assertNotIn("orientación", generico)
        self.assertNotIn("colisión", generico)
        ejecucion = modulo.error_moveit("Ejecución de la trayectoria", -4, {"tiempo_controlador"})
        self.assertIn("CONTROL_FAILED", ejecucion)
        self.assertIn("no confirmó el fin", ejecucion)
        self.assertNotIn("No se ejecutó", ejecucion)

    def test_solo_ejecuta_ruta_intermedia_completa(self):
        parcial = self.node.cartesiano.call_async.return_value
        completo = GetCartesianPath.Response()
        completo.error_code.val, completo.fraction = 1, 1.0
        completo.solution.joint_trajectory.joint_names = modulo.JOINTS
        p = JointTrajectoryPoint()
        p.positions = [.1]*6
        completo.solution.joint_trajectory.points = [p]
        self.node.cartesiano.call_async.side_effect = [parcial, parcial, self.listo(completo)]
        self.node.ejecutor.send_goal_async.return_value = Future()
        self.node.mover(.35, 0., .35, self.resultados.append)
        self.assertEqual(self.node.cartesiano.call_async.call_count, 3)
        peticiones = [c.args[0] for c in self.node.cartesiano.call_async.call_args_list]
        self.assertEqual(len(peticiones[0].waypoints), 1)
        self.assertGreater(len(peticiones[-1].waypoints), 1)
        self.assertTrue(all(p.avoid_collisions for p in peticiones))
        self.node.ejecutor.send_goal_async.assert_called_once()
        self.assertEqual(self.node.ejecutor.send_goal_async.call_args.args[0].trajectory, completo.solution)
        self.node.cliente.send_goal_async.assert_not_called()

    def test_sin_ik_no_intenta_planificar_ni_ejecutar(self):
        ik = GetPositionIK.Response()
        ik.error_code.val = -31
        self.node.ik.call_async.return_value = self.listo(ik)
        self.node.mover(.42, .11, .76, self.resultados.append, preparar=True)
        self.assertIn('varias semillas', self.resultados[0])
        self.node.cartesiano.call_async.assert_not_called()
        self.node.cliente.send_goal_async.assert_not_called()

    def test_reintenta_ik_con_semillas_distintas(self):
        correcto = self.node.ik.call_async.return_value
        fallo = GetPositionIK.Response()
        fallo.error_code.val = -31
        self.node.ik.call_async.side_effect = [self.listo(fallo)] + [correcto]*8
        self.node.mover(.35, 0., .35, self.resultados.append, permitir_curva=False)
        self.assertGreater(self.node.ik.call_async.call_count, 1)
        llamadas = self.node.ik.call_async.call_args_list
        self.assertNotEqual(list(llamadas[0].args[0].ik_request.robot_state.joint_state.position),
                            list(llamadas[1].args[0].ik_request.robot_state.joint_state.position))
        self.assertTrue(all(c.args[0].ik_request.avoid_collisions for c in llamadas))

    def test_simulacion_prueba_girar_sin_desactivar_colisiones(self):
        self.node.pinza_simulada = True
        correcto = self.node.ik.call_async.return_value
        fallo = GetPositionIK.Response()
        fallo.error_code.val = -31
        respuestas = []
        def responder(peticion):
            respuestas.append(peticion)
            orientacion = peticion.ik_request.pose_stamped.pose.orientation
            return correcto if abs(orientacion.y) > .1 else self.listo(fallo)
        self.node.ik.call_async.side_effect = responder

        self.node.mover(.35, .10, .35, self.resultados.append,
                        permitir_curva=False, permitir_giro=True)

        self.assertTrue(all(p.ik_request.avoid_collisions for p in respuestas))
        solicitud = self.node.cartesiano.call_async.call_args.args[0]
        self.assertTrue(solicitud.avoid_collisions)
        self.assertGreater(abs(solicitud.waypoints[-1].orientation.y), .1)
        restriccion = solicitud.path_constraints.orientation_constraints[0]
        self.assertAlmostEqual(restriccion.absolute_z_axis_tolerance, math.pi)
        self.assertAlmostEqual(restriccion.absolute_x_axis_tolerance, modulo.TOL_ORIENTACION)

    def test_inclinacion_solo_en_simulacion_y_con_colisiones(self):
        correcto = self.node.ik.call_async.return_value
        fallo = GetPositionIK.Response()
        fallo.error_code.val = -31
        def responder(peticion):
            q = peticion.ik_request.pose_stamped.pose.orientation
            inclinada = math.hypot(q.z, q.w) > .1
            return correcto if inclinada else self.listo(fallo)
        self.node.ik.call_async.side_effect = responder
        punto = (.50, .175, .23)

        self.node.mover(*punto, self.resultados.append, preparar=True, permitir_inclinacion=True)
        self.assertIn('No se encontró postura', self.resultados[0])
        self.node.cliente.send_goal_async.assert_not_called()

        self.node.pinza_simulada = True
        self.node.ik.call_async.reset_mock()
        self.node.mover(*punto, self.resultados.append, preparar=True, permitir_inclinacion=True)
        llamadas = [c.args[0] for c in self.node.ik.call_async.call_args_list]
        self.assertTrue(all(p.ik_request.avoid_collisions for p in llamadas))
        q = llamadas[-1].ik_request.pose_stamped.pose.orientation
        self.assertAlmostEqual(math.hypot(q.z, q.w), math.sin(math.radians(15)/2))
        self.assertTrue(self.node.cliente.send_goal_async.call_args.args[0].planning_options.plan_only)

    def test_descenso_inclinado_conserva_el_angulo_y_la_recta(self):
        self.node.pinza_simulada = True
        q = self.node.tf.lookup_transform.return_value.transform.rotation
        q.x, q.y, q.z, q.w = next(modulo.orientaciones_inclinadas(.25, 0.))
        self.node.mover(.25, 0., .25, self.resultados.append, permitir_inclinacion=True)

        self.node.cartesiano.call_async.assert_called_once()
        solicitud = self.node.cartesiano.call_async.call_args.args[0]
        self.assertTrue(solicitud.avoid_collisions)
        self.assertEqual(solicitud.waypoints[-1].orientation, q)
        restriccion = solicitud.path_constraints.orientation_constraints[0]
        self.assertEqual(restriccion.orientation, q)
        self.assertAlmostEqual(restriccion.absolute_x_axis_tolerance, modulo.TOL_ORIENTACION)
        self.node.cliente.send_goal_async.assert_not_called()

    def test_descenso_con_muñeca_girada_conserva_orientacion(self):
        self.node.pinza_simulada = True
        q = self.node.tf.lookup_transform.return_value.transform.rotation
        q.x, q.y = math.cos(math.pi/4), math.sin(math.pi/4)
        self.node.mover(.25, 0., .25, self.resultados.append, permitir_giro=True)
        solicitud = self.node.cartesiano.call_async.call_args.args[0]
        self.assertEqual(solicitud.waypoints[-1].orientation, q)
        restriccion = solicitud.path_constraints.orientation_constraints[0]
        self.assertEqual(restriccion.orientation, q)
        self.assertAlmostEqual(restriccion.absolute_z_axis_tolerance, modulo.TOL_ORIENTACION)
        self.node.cliente.send_goal_async.assert_not_called()

    def test_orden_vertical_no_permite_rodeo(self):
        self.node.mover(.25, 0., .25, self.resultados.append, permitir_curva=True)
        self.assertEqual(self.node.cartesiano.call_async.call_count, 1)
        self.node.cliente.send_goal_async.assert_not_called()
        self.assertIn('debe ser recta', self.resultados[0])

    def test_diagnostico_colision_no_ejecuta_solucion_sin_filtro(self):
        correcto = self.node.ik.call_async.return_value
        fallo = GetPositionIK.Response()
        fallo.error_code.val = -31
        cantidad = len(modulo.semillas_ik(self.node.posiciones))
        self.node.ik.call_async.side_effect = [self.listo(fallo)]*cantidad + [correcto]
        estado = GetStateValidity.Response()
        contacto = ContactInformation()
        contacto.contact_body_1 = 'semillero_pieza_virtual'
        contacto.contact_body_2 = 'left_finger_dist_link'
        estado.contacts = [contacto]
        self.node.validez.call_async.return_value = self.listo(estado)
        self.node.mover(.27, 0., .18, self.resultados.append)
        self.assertIn('semillero_pieza_virtual', self.resultados[0])
        self.assertFalse(self.node.ik.call_async.call_args.args[0].ik_request.avoid_collisions)
        self.node.ejecutor.send_goal_async.assert_not_called()
        self.node.cartesiano.call_async.assert_not_called()
        self.node.ejecutor.send_goal_async.assert_not_called()

    def test_cancelar_ik_pendiente_impide_ejecucion_tardia(self):
        pendiente = Future()
        self.node.ik.call_async.return_value = pendiente
        self.node.mover(.35, 0., .35, self.resultados.append)
        self.node.cancelar()
        ik = GetPositionIK.Response()
        ik.error_code.val = 1
        pendiente.set_result(ik)
        self.assertIn('cancelada', self.resultados[0])
        self.node.cartesiano.call_async.assert_not_called()
        self.node.cliente.send_goal_async.assert_not_called()

    def pinza_responde(self, estado, reached_goal=True, stalled=False, posicion=.9):
        self.node.pinza = Mock()
        self.node.pinza.server_is_ready.return_value = True
        resultado = SimpleNamespace(status=estado, result=SimpleNamespace(
            position=posicion, reached_goal=reached_goal, stalled=stalled))
        manejador = Mock(accepted=True)
        manejador.get_result_async.return_value = self.listo(resultado)
        self.node.pinza.send_goal_async.return_value = self.listo(manejador)

    def test_pinza_envia_posicion_y_fuerza_sin_mover_el_brazo(self):
        self.pinza_responde(modulo.GoalStatus.STATUS_SUCCEEDED)
        self.node.mover_pinza(modulo.PINZA_CERRADA, modulo.FUERZA_CERRAR, self.resultados.append)
        meta = self.node.pinza.send_goal_async.call_args.args[0]
        self.assertEqual((meta.command.position, meta.command.max_effort), (.90, 40.0))
        self.assertEqual(self.resultados, [('Pinza en 0.900.', True)])
        self.assertFalse(self.node.ocupado)
        self.node.cliente.send_goal_async.assert_not_called()
        self.node.ejecutor.send_goal_async.assert_not_called()

    def test_pinza_frenada_por_una_pieza_cuenta_como_exito(self):
        self.pinza_responde(modulo.GoalStatus.STATUS_SUCCEEDED, reached_goal=False, stalled=True, posicion=.7)
        self.node.mover_pinza(modulo.PINZA_CERRADA, modulo.FUERZA_CERRAR, self.resultados.append)
        texto, exito = self.resultados[0]
        self.assertTrue(exito)
        self.assertIn('sujetando', texto)

    def test_pinza_sin_controlador_o_abortada_informa_error(self):
        self.node.pinza = Mock()
        self.node.pinza.server_is_ready.return_value = False
        self.node.mover_pinza(modulo.PINZA_ABIERTA, modulo.FUERZA_ABRIR, self.resultados.append)
        self.assertEqual(self.resultados[0][1], False)
        self.node.pinza.send_goal_async.assert_not_called()
        self.pinza_responde(modulo.GoalStatus.STATUS_ABORTED)
        self.node.mover_pinza(modulo.PINZA_ABIERTA, modulo.FUERZA_ABRIR, self.resultados.append)
        self.assertEqual(self.resultados[1][1], False)
        self.assertFalse(self.node.ocupado)

    def test_valores_de_pinza_dentro_del_rango_del_urdf(self):
        for valor in (modulo.PINZA_ABIERTA, modulo.PINZA_CERRADA):
            self.assertTrue(0.0 <= valor <= 0.96)
        self.assertLess(modulo.PINZA_ABIERTA, modulo.PINZA_CERRADA)


@unittest.skipUnless(ROS, "Requiere ROS Humble")
class EstadoCicloTest(unittest.TestCase):
    def app(self):
        from brazo_kinova.simulacion.escena_virtual import Pieza

        activa = Pieza(100, "Rey", "Blanca")
        otra = Pieza(101, "Peón", "Negra")
        app = modulo.App.__new__(modulo.App)
        app.tablero_editable = SimpleNamespace(piezas={"e4": activa, "b5": otra}, en_pinza=None)
        app.escena_incierta = False
        app.ciclo_cancelado = False
        app.origen_ciclo, app.destino_ciclo = "h1", "a8"
        app.espera = None
        app.pasos_ciclo = modulo.deque()
        app.estado = Mock()
        app.bloquear = Mock()
        app.restaurar_contacto = lambda continuar: continuar()
        return app, activa, otra

    def test_fallos_antes_durante_y_despues_del_transporte(self):
        for letra, origen, destino, sujeta in (
                ("b", "e4", None, False), ("e", None, None, True), ("h", None, "e5", False)):
            with self.subTest(letra=letra):
                app, activa, otra = self.app()
                app.paso_ciclo = (letra, "movimiento de prueba", "mover", ())
                app.pasos_ciclo.append(("h", "salir", "mover", ()))
                if origen is None:
                    del app.tablero_editable.piezas["e4"]
                if destino:
                    app.tablero_editable.piezas[destino] = activa
                if sujeta:
                    app.tablero_editable.en_pinza = activa

                app.terminado(-4)

                esperado = {"b5": otra}
                if origen or destino:
                    esperado[origen or destino] = activa
                self.assertEqual(app.tablero_editable.piezas, esperado)
                self.assertEqual(app.pieza_en_pinza, sujeta)
                self.assertFalse(app.pasos_ciclo)
                mensaje = app.estado.config.call_args.kwargs["text"]
                self.assertIn("Ciclo detenido", mensaje)
                self.assertEqual("Reiniciar simulación" in mensaje, sujeta)

    def test_escena_sin_confirmar_no_aplica_cambios_al_inventario(self):
        app, activa, otra = self.app()
        app.root, app.resultados = Mock(), queue.Queue()
        app.operacion_escena = None
        confirmar = Mock()
        futuro = Future()
        app.esperar_escena(lambda: futuro, confirmar)
        futuro.set_result(SimpleNamespace(success=False))
        app.resultados.get_nowait()()

        confirmar.assert_not_called()
        self.assertTrue(app.escena_incierta)
        self.assertEqual(app.tablero_editable.piezas, {"e4": activa, "b5": otra})
        self.assertIn("Reiniciar simulación", app.estado.config.call_args.kwargs["text"])


if __name__ == '__main__':
    unittest.main()
