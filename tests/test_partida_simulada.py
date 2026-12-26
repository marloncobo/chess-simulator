import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import chess

from brazo_kinova.simulacion.escena_virtual import piezas_iniciales
from brazo_kinova.simulacion.partida import PartidaSimulada, iniciales


class TestPartidaSimulada(unittest.TestCase):
    def setUp(self):
        self.p = PartidaSimulada("motor-ficticio")
        self.addCleanup(self.p.cerrar)
        self.t = SimpleNamespace(en_pinza=None, piezas=piezas_iniciales(
            {"piezas_editables": iniciales()}, editable=True))
        self.p.iniciar(self.t)

    def jugar(self, blancas, negras, captura=None):
        self.p._jugar = Mock(return_value=chess.Move.from_uci(negras))
        for uci in (blancas, negras):
            origen, destino, victima = self.p.preparar(self.t, uci)
            self.assertEqual((origen, destino), (uci[:2], uci[2:]))
            with self.assertRaises(ValueError):
                self.p.preparar(self.t, uci)
            with self.assertRaises(ValueError):
                self.p.confirmar(self.t)
            self.assertEqual(self.p.estado, "traslado")
            if uci == negras:
                self.assertEqual(victima, captura)
            if victima:
                del self.t.piezas[victima]
            self.t.piezas[destino] = self.t.piezas.pop(origen)
            self.p.confirmar(self.t)
            if uci == blancas:
                self.assertEqual(self.p.estado, "motor")
                self.p._busqueda.result(timeout=2)
                self.p.actualizar()
                self.assertEqual(self.p.ultima_jugada, negras)
        self.assertEqual(self.p.estado, "jugador")

    def test_captura(self):
        self.jugar("e2e4", "d7d5")
        self.jugar("g1f3", "d5e4", "e4")

    def test_al_paso(self):
        self.jugar("a2a3", "d7d5")
        self.jugar("a3a4", "d5d4")
        self.jugar("e2e4", "d4e3", "e4")

    def test_ilegal(self):
        with self.assertRaises(ValueError):
            self.p.preparar(self.t, "e2e5")
        self.assertEqual(self.p.estado, "jugador")

    def test_captura_espera_escena_y_retirada(self):
        try:
            from brazo_kinova.control import mover_xyz
        except ImportError:
            self.skipTest("Requiere ROS")
        from brazo_kinova.control.agarre import cargar_agarre
        from brazo_kinova.control.conversion import cargar_base

        self.jugar("e2e4", "d7d5")
        self.p._jugar = Mock(return_value=chess.Move.from_uci("d5e4"))
        self.p.preparar(self.t, "g1f3")
        self.t.piezas["f3"] = self.t.piezas.pop("g1")
        self.p.confirmar(self.t)
        self.p._busqueda.result(timeout=2)
        app = mover_xyz.App.__new__(mover_xyz.App)
        app.partida, app.tablero_editable = self.p, self.t
        app.brazo = Mock(pinza_simulada=True)
        app.en_movimiento = app.escena_incierta = False
        app.base_tablero, app.agarre = cargar_base(), cargar_agarre()
        app.origen, app.destino = Mock(), Mock()
        app.permitir_giro = app.permitir_inclinacion_ciclo = Mock()
        app.permitir_giro.get.return_value = False
        app.pasos_ciclo = mover_xyz.deque()
        app.resultados = mover_xyz.queue.Queue()
        app.root, app.estado, app.bloquear = Mock(), Mock(), Mock()
        app.esperar_escena, app.refrescar_tablero, app.enviar_paso = Mock(), Mock(), Mock()
        self.t.borradas, self.t.quitar = set(), Mock()
        victima = self.t.piezas["e4"]
        app.recibir()
        app.recibir()
        app.esperar_escena.assert_called_once()
        solicitar, confirmar = app.esperar_escena.call_args.args
        solicitar()
        self.t.quitar.assert_called_once_with(victima)
        app.enviar_paso.assert_not_called()
        confirmar(None)
        self.assertIn(victima.id, self.t.borradas)
        app.enviar_paso.assert_called_once()
        self.t.piezas["e4"] = self.t.piezas.pop("d5")
        app.paso_ciclo = app.pasos_ciclo.pop()
        app.pasos_ciclo.clear()
        app.espera = None
        # La primera restauración consume la matriz. Las siguientes son inmediatas.
        app.acm_ciclo = Mock()
        app.esperar_escena.reset_mock()
        app.terminado(1)
        self.assertEqual(self.p.estado, "traslado")
        app.esperar_escena.call_args.args[1](None)
        self.assertEqual(self.p.estado, "jugador")
