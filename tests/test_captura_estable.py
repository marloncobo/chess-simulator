import unittest

import numpy as np

from chess_simulator.captura_estable import diferencia, esperar_quietud


def cuadro(valor, forma=(40, 60)):
    return np.full(forma, valor, np.uint8)


class CapturaEstableTest(unittest.TestCase):
    def test_escena_quieta_devuelve_ultimo_cuadro_de_la_racha(self):
        cuadros = [cuadro(100)] * 10
        # Tres cambios quietos: 0→1, 1→2, 2→3; la foto es el cuadro 3.
        self.assertEqual(esperar_quietud(cuadros, 2.0, 3), 3)
        self.assertEqual(esperar_quietud(cuadros, 2.0, 1), 1)

    def test_escena_que_cambia_y_luego_se_detiene(self):
        movimiento = [cuadro(0), cuadro(80), cuadro(10), cuadro(90), cuadro(20)]
        quietos = [cuadro(20)] * 5          # índices 5 a 9
        # 4→5 ya es quieto (20 = 20): cambios quietos en 5, 6, 7.
        self.assertEqual(esperar_quietud(movimiento + quietos, 2.0, 3), 7)

    def test_movimiento_en_medio_reinicia_la_cuenta(self):
        cuadros = [cuadro(50)] * 3 + [cuadro(150)] + [cuadro(150)] * 4
        # 0→1, 1→2 quietos (racha 2), 2→3 cambia (racha 0), luego 4, 5, 6.
        self.assertEqual(esperar_quietud(cuadros, 2.0, 3), 6)

    def test_ruido_pequeno_cuenta_como_quieto(self):
        rng = np.random.default_rng(0)
        base = rng.integers(60, 200, (40, 60, 3), dtype=np.uint8)
        cuadros = [np.clip(base.astype(int) + rng.integers(-1, 2, base.shape), 0, 255).astype(np.uint8)
                   for _ in range(6)]
        self.assertLess(diferencia(cuadros[0], cuadros[1]), 2.0)
        self.assertEqual(esperar_quietud(cuadros, 2.0, 4), 4)

    def test_escena_que_nunca_se_detiene_devuelve_none(self):
        cuadros = [cuadro(0 if i % 2 else 200) for i in range(30)]
        self.assertIsNone(esperar_quietud(cuadros, 5.0, 2))
        self.assertIsNone(esperar_quietud([], 5.0, 2))
        self.assertIsNone(esperar_quietud([cuadro(10)], 5.0, 1))

    def test_no_lee_mas_cuadros_de_los_necesarios(self):
        leidos = []

        def camara():
            for i in range(100):
                leidos.append(i)
                yield cuadro(30)
        self.assertEqual(esperar_quietud(camara(), 2.0, 2), 2)
        self.assertEqual(leidos, [0, 1, 2])

    def test_parametros_invalidos(self):
        cuadros = [cuadro(0)] * 3
        for umbral in (0, -1, float("nan"), float("inf"), True, "2"):
            with self.subTest(umbral=umbral), self.assertRaises(ValueError):
                esperar_quietud(cuadros, umbral, 2)
        for minimo in (0, -1, 1.5, True, "2"):
            with self.subTest(frames_minimos=minimo), self.assertRaises(ValueError):
                esperar_quietud(cuadros, 2.0, minimo)

    def test_cuadros_invalidos(self):
        with self.assertRaises(ValueError):
            esperar_quietud([cuadro(0), cuadro(0, (40, 61))], 2.0, 1)
        with self.assertRaises(ValueError):
            esperar_quietud([np.zeros((4, 4, 2), np.uint8)], 2.0, 1)
        with self.assertRaises(ValueError):
            esperar_quietud([np.zeros((0, 4), np.uint8)], 2.0, 1)


if __name__ == "__main__":
    unittest.main()
