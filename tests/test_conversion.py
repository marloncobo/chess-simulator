import importlib.util
import json
from pathlib import Path
import unittest

from chess_simulator.coordenadas_tablero import TableroFisico

CARPETA = Path(__file__).resolve().parents[1]/'brazo_kinova'
spec = importlib.util.spec_from_file_location('conversion', CARPETA/'conversion.py')
conversion = importlib.util.module_from_spec(spec)
spec.loader.exec_module(conversion)

try:
    import rclpy  # noqa: F401
except ImportError:
    ROS = False
else:
    ROS = True
    spec = importlib.util.spec_from_file_location('escena_virtual', CARPETA/'escena_virtual.py')
    escena = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(escena)

ANCHO, ALTO = .40, .3975


class ConversionTest(unittest.TestCase):
    def setUp(self):
        self.base = conversion.cargar_base()

    def convertir(self, x, y, base=None, ancho=ANCHO, alto=ALTO, altura=0.0):
        return conversion.de_camara_a_base(x, y, base or self.base, ancho, alto, altura)

    def assertPunto(self, obtenido, esperado):
        for o, e in zip(obtenido, esperado):
            self.assertAlmostEqual(o, e)

    def test_esquinas_y_centro(self):
        # Cámara: X a8→h8 (ancho), Y a8→a1 (alto). Base: +X filas 1→8, +Y columnas a→h.
        esperado = {'a8': ((0, 0), (.47875, -.20, 0)),
                    'h8': ((ANCHO, 0), (.47875, .20, 0)),
                    'a1': ((0, ALTO), (.08125, -.20, 0)),
                    'h1': ((ANCHO, ALTO), (.08125, .20, 0)),
                    'centro': ((ANCHO/2, ALTO/2), (.28, 0, 0))}
        for nombre, ((x, y), punto) in esperado.items():
            with self.subTest(esquina=nombre):
                self.assertPunto(self.convertir(x, y), punto)

    def test_z_suma_superficie_y_altura_de_pieza(self):
        self.assertAlmostEqual(self.convertir(.2, .2, altura=.06)[2], .06)

    def test_ancho_distinto_de_alto_intercambia_ejes(self):
        base = {'estado': 'provisional', 'rotacion_z_grados': 90,
                'esquina_a8_en_base_m': {'x': .5, 'y': -.2, 'z': .01}}
        # Avanzar en X de la cámara mueve +Y de la base; avanzar en Y mueve −X.
        self.assertPunto(self.convertir(.40, 0, base, .40, .48), (.5, .2, .01))
        self.assertPunto(self.convertir(0, .48, base, .40, .48), (.02, -.2, .01))
        self.assertPunto(self.convertir(.40, .48, base, .40, .48, .06), (.02, .2, .07))
        with self.assertRaises(ValueError):
            self.convertir(.45, 0, base, .40, .48)   # cabe en el alto, no en el ancho

    def test_centros_de_casilla_coinciden_con_tablero_fisico(self):
        tablero = TableroFisico('real', ANCHO, ALTO)
        for casilla in ('a8', 'h1', 'd4', 'e5'):
            with self.subTest(casilla=casilla):
                self.assertPunto(conversion.centro_casilla_camara(casilla, ANCHO, ALTO),
                                 tablero.centro(casilla))

    def test_rechaza_fuera_de_rango_y_no_finitos(self):
        for x, y in ((-.001, 0), (ANCHO+.001, 0), (0, -.001), (0, ALTO+.001),
                     (float('nan'), 0), (0, float('inf')), (True, 0)):
            with self.subTest(x=x, y=y), self.assertRaises(ValueError):
                self.convertir(x, y)
        for ancho, alto in ((0, ALTO), (ANCHO, -1)):
            with self.subTest(ancho=ancho, alto=alto), self.assertRaises(ValueError):
                self.convertir(0, 0, ancho=ancho, alto=alto)

    def test_rechaza_base_invalida(self):
        for cambio in ({'estado': 'medida'}, {'estado': None}, {'rotacion_z_grados': float('nan')},
                       {'esquina_a8_en_base_m': {'x': 0, 'y': 0}},
                       {'esquina_a8_en_base_m': {'x': float('nan'), 'y': 0, 'z': 0}}):
            with self.subTest(cambio=cambio), self.assertRaises(ValueError):
                self.convertir(0, 0, base={**self.base, **cambio})

    def test_base_coincide_con_centro_de_escena_virtual(self):
        config = json.loads((CARPETA/'escena_virtual.json').read_text(encoding='utf-8'))
        x, y, z = self.convertir(config['ancho_tablero_m']/2, config['alto_tablero_m']/2,
                                 ancho=config['ancho_tablero_m'], alto=config['alto_tablero_m'])
        self.assertAlmostEqual(x, config['centro_x_m'])
        self.assertAlmostEqual(y, config['centro_y_m'])
        self.assertAlmostEqual(z, config['superficie_z_m'])

    @unittest.skipUnless(ROS, 'Requiere ROS Humble')
    def test_las_64_casillas_coinciden_con_escena_virtual(self):
        config = escena.cargar_config(escena.CONFIG)
        for fila in '12345678':
            for columna in 'abcdefgh':
                casilla = columna + fila
                with self.subTest(casilla=casilla):
                    x, y, _ = conversion.casilla_a_base(casilla, self.base,
                                                        config['ancho_tablero_m'], config['alto_tablero_m'])
                    ex, ey = escena.centro_casilla(config, casilla)
                    self.assertAlmostEqual(x, ex)
                    self.assertAlmostEqual(y, ey)


if __name__ == '__main__':
    unittest.main()
