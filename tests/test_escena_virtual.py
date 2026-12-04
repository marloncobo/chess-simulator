import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
import yaml

try:
    import rclpy
    from moveit_msgs.msg import CollisionObject
except ImportError:
    ROS = False
else:
    ROS = True
    carpeta = Path(__file__).resolve().parents[1] / 'brazo_kinova'
    sys.path.insert(0, str(carpeta))
    try:
        spec = importlib.util.spec_from_file_location('escena_virtual', carpeta / 'escena_virtual.py')
        escena = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(escena)
    finally:
        sys.path.pop(0)


@unittest.skipUnless(ROS, 'Requiere ROS Humble')
class EscenaTest(unittest.TestCase):
    def setUp(self):
        self.config = escena.cargar_config(escena.CONFIG)
        # Geometría de referencia independiente de la ubicación elegida por el usuario.
        self.config['centro_x_m'] = .40
        self.config['centro_y_m'] = 0.0

    def test_medidas_y_contacto_tablero_pieza(self):
        tablero, pieza = escena.objetos(self.config)
        self.assertEqual(tablero.id, escena.TABLERO)
        self.assertEqual(pieza.id, escena.PIEZA)
        # (X, Y, Z) = [alto 8→1, ancho a→h, grosor]
        self.assertEqual(list(tablero.primitives[0].dimensions), [.40, .40, .02])
        self.assertEqual(list(pieza.primitives[0].dimensions), [.06, .015])
        superficie = self.config['superficie_z_m']
        self.assertAlmostEqual(tablero.primitive_poses[0].position.z + .01, superficie)
        self.assertAlmostEqual(pieza.primitive_poses[0].position.z - .03, superficie)
        self.assertEqual(pieza.operation, CollisionObject.ADD)

    def test_casillas_en_su_sistema_de_referencia(self):
        # Tablero cuadrado de 0.44 m. La fila 8 es la más próxima a la base.
        self.config['ancho_tablero_m'] = self.config['alto_tablero_m'] = .44
        self.assertAlmostEqual(escena.centro_casilla(self.config, 'a1')[0], .5925)
        self.assertAlmostEqual(escena.centro_casilla(self.config, 'h8')[1], .1925)
        x, y = escena.centro_casilla(self.config, 'd4')
        self.assertAlmostEqual(x, .4275)
        self.assertAlmostEqual(y, -.0275)

    def test_esquinas_con_ancho_distinto_de_alto(self):
        # ancho 0.40 (a→h, eje Y): paso_y = 0.05; alto 0.3975 (8→1, eje X): paso_x = 0.0496875.
        self.config['ancho_tablero_m'], self.config['alto_tablero_m'] = .40, .3975
        esperado = {'a8': (.22609375, -.175), 'h8': (.22609375, .175),
                    'a1': (.57390625, -.175), 'h1': (.57390625, .175)}
        for casilla, (x, y) in esperado.items():
            with self.subTest(casilla=casilla):
                cx, cy = escena.centro_casilla(self.config, casilla)
                self.assertAlmostEqual(cx, x)
                self.assertAlmostEqual(cy, y)
        cuadro = escena.marcas(self.config).markers[0]
        self.assertAlmostEqual(cuadro.scale.x, .0496875)
        self.assertAlmostEqual(cuadro.scale.y, .05)

    def test_rechaza_ancho_o_alto_no_positivo(self):
        for clave in ('ancho_tablero_m', 'alto_tablero_m'):
            for valor in (0, -.40):
                with self.subTest(clave=clave, valor=valor), tempfile.TemporaryDirectory() as carpeta:
                    archivo = Path(carpeta)/'escena.json'
                    archivo.write_text(json.dumps({**self.config, clave: valor}), encoding='utf-8')
                    with self.assertRaises(ValueError):
                        escena.cargar_config(archivo)

    def test_marcas_coinciden_con_objeto_colision(self):
        marcas = escena.marcas(self.config).markers
        self.assertEqual(len(marcas), 69)
        self.assertEqual(len({m.id for m in marcas}), len(marcas))
        self.assertEqual(marcas[64].pose, escena.objetos(self.config)[1].primitive_poses[0])
        self.assertTrue(all(m.header.frame_id == 'base_link' for m in marcas))

    def test_rviz_escucha_el_tema_de_la_escena(self):
        archivo = escena.CONFIG.with_name('brazo.rviz')
        config = yaml.safe_load(archivo.read_text(encoding='utf-8'))
        displays = config['Visualization Manager']['Displays']
        marcador = next(d for d in displays if d['Class'] == 'rviz_default_plugins/MarkerArray')
        self.assertEqual(marcador['Topic']['Value'], '/semillero/escena_virtual')
        self.assertEqual(marcador['Topic']['Durability Policy'], 'Transient Local')

    def test_configuracion_invalida(self):
        # alto 0.2 → casilla de 0.025 m en X, más estrecha que la pieza de 0.03 m.
        for cambio in ({'casilla_pieza': 'j9'}, {'ancho_tablero_m': -1},
                       {'altura_pieza_m': float('nan')}, {'diametro_pieza_m': .1},
                       {'alto_tablero_m': .2}):
            with self.subTest(cambio=cambio), tempfile.TemporaryDirectory() as carpeta:
                archivo = Path(carpeta)/'escena.json'
                archivo.write_text(json.dumps({**self.config, **cambio}), encoding='utf-8')
                with self.assertRaises(ValueError):
                    escena.cargar_config(archivo)


if __name__ == '__main__':
    unittest.main()
