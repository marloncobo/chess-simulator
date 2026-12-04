import importlib.util
from pathlib import Path
import sys
import unittest

from chess_simulator.coordenadas_tablero import TableroFisico

CARPETA = Path(__file__).resolve().parents[1]/'brazo_kinova'
sys.path.insert(0, str(CARPETA))
try:
    spec = importlib.util.spec_from_file_location('conversion', CARPETA/'conversion.py')
    conversion = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(conversion)
    spec = importlib.util.spec_from_file_location('escena_virtual', CARPETA/'escena_virtual.py')
    escena = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(escena)
finally:
    sys.path.pop(0)

# Tabla confirmada con la calibración del montaje real (GUI de mover_xyz).
TABLA = {'a8': (.150, -.175), 'h8': (.150, .175), 'e4': (.350, .025),
         'd5': (.300, -.025), 'a1': (.500, -.175), 'h1': (.500, .175)}


class CasillasTest(unittest.TestCase):
    def setUp(self):
        self.base = conversion.cargar_base()

    def assertPunto(self, obtenido, esperado):
        self.assertEqual(len(obtenido), len(esperado))
        for o, e in zip(obtenido, esperado):
            self.assertAlmostEqual(o, e)

    def test_base_es_la_referencia_medida(self):
        self.assertEqual(self.base['estado'], 'medido')
        self.assertEqual(self.base['referencia'], {'casilla': 'a8', 'x': .15, 'z': -.175})
        self.assertEqual(self.base['lado_casilla_m'], .05)

    def test_tabla_confirmada(self):
        for casilla, punto in TABLA.items():
            with self.subTest(casilla=casilla):
                self.assertPunto(conversion.casilla_a_gui(casilla, self.base), punto)

    def test_linea_d_e_de_la_fila_8_esta_en_z_0_y_x_015(self):
        (xd, zd), (xe, ze) = (conversion.casilla_a_gui(c, self.base) for c in ('d8', 'e8'))
        self.assertAlmostEqual((zd + ze)/2, 0)
        self.assertAlmostEqual(xd, .15)
        self.assertAlmostEqual(xe, .15)

    def test_las_64_casillas_a_5_cm_de_sus_vecinas(self):
        for fila in range(1, 9):
            for columna in 'abcdefgh':
                casilla = f'{columna}{fila}'
                x, z = conversion.casilla_a_gui(casilla, self.base)
                with self.subTest(casilla=casilla):
                    self.assertAlmostEqual(x, .15 + (8 - fila)*.05)
                    self.assertAlmostEqual(z, -.175 + 'abcdefgh'.index(columna)*.05)

    def test_otra_casilla_de_referencia_da_las_mismas_coordenadas(self):
        # Medir sobre e4 en vez de a8 debe dar el mismo tablero.
        otra = {**self.base, 'referencia': {'casilla': 'e4', 'x': .35, 'z': .025}}
        for casilla in ('a8', 'h1', 'c6', 'g2'):
            with self.subTest(casilla=casilla):
                self.assertPunto(conversion.casilla_a_gui(casilla, otra),
                                 conversion.casilla_a_gui(casilla, self.base))

    def test_base_link_es_x_z_y_de_la_gui(self):
        # Brazo.mover recibe (X, Z, Y): adelante, lateral y altura.
        self.assertPunto(conversion.casilla_a_base('e4', self.base, .013), (.35, .025, .013))
        self.assertPunto(conversion.gui_a_ros(1, 2, 3), (1, 3, 2))

    def test_rechaza_casillas_invalidas(self):
        for casilla in ('i1', 'a9', 'a0', 'A1', 'e', 'e44', None, 44):
            with self.subTest(casilla=casilla), self.assertRaises(ValueError):
                conversion.casilla_a_gui(casilla, self.base)

    def test_rechaza_base_invalida(self):
        ref = self.base['referencia']
        for cambio in ({'estado': 'medida'}, {'estado': None}, {'lado_casilla_m': 0},
                       {'lado_casilla_m': float('nan')}, {'lado_casilla_m': True},
                       {'referencia': {**ref, 'casilla': 'z9'}},
                       {'referencia': {**ref, 'x': float('inf')}},
                       {'referencia': {'casilla': 'a8', 'x': .15}}, {'referencia': None}):
            with self.subTest(cambio=cambio), self.assertRaises(ValueError):
                conversion.casilla_a_gui('e4', {**self.base, **cambio})
        with self.assertRaises(ValueError):
            conversion.casilla_a_base('e4', self.base, float('nan'))

    def test_centros_de_casilla_coinciden_con_tablero_fisico(self):
        tablero = TableroFisico('real', .40, .40)
        for casilla in ('a8', 'h1', 'd4', 'e5'):
            with self.subTest(casilla=casilla):
                self.assertPunto(conversion.centro_casilla_camara(casilla, .40, .40),
                                 tablero.centro(casilla))

    def test_casilla_de_punto(self):
        casilla = conversion.casilla_de_punto
        self.assertEqual(casilla(0, 0, .40, .40), 'a8')
        self.assertEqual(casilla(.40, .40, .40, .40), 'h1')
        self.assertEqual(casilla(.05, 0, .40, .40), 'b8')     # borde interior: casilla siguiente
        with self.assertRaises(ValueError):
            casilla(.41, 0, .40, .40)


class EscenaVirtualTest(unittest.TestCase):
    """El tablero de RViz está donde el brazo cree que están las casillas."""

    def setUp(self):
        self.base = conversion.cargar_base()
        self.config = escena.cargar_config(escena.CONFIG)

    def test_tablero_de_40_cm_centrado_en_la_referencia(self):
        self.assertAlmostEqual(self.config['ancho_tablero_m'], .40)
        self.assertAlmostEqual(self.config['alto_tablero_m'], .40)
        self.assertAlmostEqual(self.config['centro_x_m'], .325)
        self.assertAlmostEqual(self.config['centro_y_m'], 0)

    def test_las_64_casillas_coinciden_con_conversion(self):
        for fila in '12345678':
            for columna in 'abcdefgh':
                casilla = columna + fila
                with self.subTest(casilla=casilla):
                    x, y, _ = conversion.casilla_a_base(casilla, self.base, 0)
                    ex, ey = escena.centro_casilla(self.config, casilla)
                    self.assertAlmostEqual(x, ex)
                    self.assertAlmostEqual(y, ey)

    def test_puntas_de_la_pinza_sobre_el_tablero_al_agarrar(self):
        datos = __import__('json').loads((CARPETA/'agarre.json').read_text(encoding='utf-8'))
        puntas = min(datos['agarre_y'], datos['colocacion_y']) - .130   # tool_frame bajo el montaje
        self.assertGreater(puntas, self.config['superficie_z_m'])


if __name__ == '__main__':
    unittest.main()
