import unittest
from concurrent.futures import Future
from dataclasses import replace
from unittest.mock import patch

import chess
import chess.engine

from chess_simulator.partida_stockfish import PartidaStockfish, coincide, matriz
from chess_simulator.seguimiento import Observacion


class TestPartidaStockfish(unittest.TestCase):
    def setUp(self):
        self.partida = PartidaStockfish("motor-de-prueba")
        self.addCleanup(self.partida.cerrar)
        self.secuencia = 0
        self.ahora = 0

    def observar(self, board, desconocidas=()):
        for _ in range(3):
            self.secuencia += 1
            self.ahora += 0.4
            observacion = Observacion(self.secuencia, matriz(board), not desconocidas,
                                      1, frozenset(desconocidas))
            self.partida.recibir(observacion, self.ahora)

    def test_turnos_y_confirmacion_fisica(self):
        fisico = chess.Board()
        self.observar(fisico)
        self.assertEqual(self.partida.estado, "jugador")

        fisico.push_uci("e2e4")
        self.observar(fisico, {(4, 4)})
        self.assertEqual(self.partida.estado, "jugador")

        respuesta = Future()
        with patch.object(self.partida._hilo, "submit", return_value=respuesta) as enviar:
            self.observar(fisico)
            self.assertEqual(self.partida.estado, "motor")
            self.observar(fisico)
            enviar.assert_called_once()
        respuesta.set_result(chess.Move.from_uci("e7e5"))
        self.partida.actualizar()
        self.assertEqual(self.partida.estado, "colocar")
        self.assertEqual(len(self.partida.board.move_stack), 2)
        self.observar(fisico)
        self.assertEqual(self.partida.estado, "colocar")

        fisico.push_uci("e7e5")
        self.observar(fisico, {(3, 4)})
        self.assertEqual(self.partida.estado, "colocar")
        self.observar(fisico)
        self.assertEqual(self.partida.estado, "jugador")
        self.assertEqual(self.partida.board.fen(), fisico.fen())

    def test_error_y_reintento_conservan_jugada_humana(self):
        fisico = chess.Board()
        self.observar(fisico)
        fisico.push_uci("e2e4")
        fallo, respuesta = Future(), Future()
        with patch.object(self.partida._hilo, "submit", side_effect=[fallo, respuesta]):
            self.observar(fisico)
            fallo.set_exception(chess.engine.EngineError("fallo simulado"))
            self.partida.actualizar()
            self.assertEqual(self.partida.estado, "error")
            self.assertEqual(self.partida.board.fen(), fisico.fen())
            self.partida.reintentar()
            respuesta.set_result(chess.Move.from_uci("e7e5"))
            self.partida.actualizar()
        self.assertEqual(self.partida.estado, "colocar")
        self.assertEqual(len(self.partida.board.move_stack), 2)

    def test_enroque_requiere_confirmar_la_torre(self):
        board = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        antes = matriz(board)
        board.push_uci("e1g1")
        despues = matriz(board)
        observacion = Observacion(1, despues, True, 1)
        self.assertTrue(coincide(observacion, despues, antes))
        self.assertFalse(coincide(replace(observacion, completa=False,
                                          desconocidas=frozenset({(7, 5)})), despues, antes))


if __name__ == "__main__":
    unittest.main()
