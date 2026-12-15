import json
import struct
from pathlib import Path
import tempfile
import unittest
import yaml

try:
    import rclpy
    from moveit_msgs.msg import AllowedCollisionEntry, AllowedCollisionMatrix, CollisionObject
    from visualization_msgs.msg import Marker
except ImportError:
    ROS = False
else:
    ROS = True
    from brazo_kinova.simulacion import escena_virtual as escena
    from brazo_kinova.simulacion.tablero_editable import DEDOS, permitir_contacto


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

    def test_mallas_distintas_apoyadas_en_el_tablero(self):
        superficie = self.config['superficie_z_m']
        for tipo, (archivo, _) in escena.PIEZAS.items():
            with self.subTest(tipo=tipo):
                blanca = escena.marca_pieza(self.config, casilla='d4', tipo=tipo, color='Blanca')
                negra = escena.marca_pieza(self.config, casilla='d4', tipo=tipo, color='Negra')
                malla = escena.MODELOS / f'{archivo}.stl'
                self.assertEqual(blanca.type, Marker.MESH_RESOURCE)
                self.assertEqual(blanca.mesh_resource, malla.resolve().as_uri())
                self.assertEqual(blanca.mesh_resource, negra.mesh_resource)
                self.assertGreater(blanca.color.r, negra.color.r)
                datos = malla.read_bytes()
                caras = list(struct.iter_unpack('<12fH', datos[84:]))
                self.assertEqual(len(caras), struct.unpack_from('<I', datos, 80)[0])
                alturas = [cara[i] for cara in caras for i in (5, 8, 11)]
                self.assertAlmostEqual(min(alturas), -.5)
                self.assertAlmostEqual(max(alturas), .5)
                self.assertAlmostEqual(blanca.pose.position.z - blanca.scale.z/2, superficie)
                sujeta = escena.marca_pieza(self.config, tipo=tipo, altura_agarre=.13,
                                          efector='end_effector_link')
                self.assertTrue(sujeta.frame_locked)
                self.assertEqual(sujeta.header.frame_id, 'end_effector_link')
                self.assertEqual(sujeta.pose.orientation.x, 1.0)
                self.assertEqual(sujeta.pose.orientation.w, 0.0)

    def test_tablero_editable_y_configuracion_antigua(self):
        piezas = escena.piezas_iniciales(self.config, editable=True)
        self.assertEqual(set(piezas), {'e4', 'b5', 'f6'})
        self.assertEqual(len({p.objeto_id for p in piezas.values()}), 3)
        self.assertEqual(set(escena.piezas_iniciales(self.config)), {'d4'})
        heredada = {k: v for k, v in self.config.items() if k != 'piezas_editables'}
        self.assertEqual(set(escena.piezas_iniciales(heredada, editable=True)), {'d4'})
        datos = [dict(casilla='e4', tipo='Rey', color='Blanca')] * 2
        with self.assertRaisesRegex(ValueError, 'dos piezas'):
            escena.piezas_iniciales({'piezas': datos}, editable=True)

    def test_objeto_adjuntado_conserva_identidad_y_su_altura(self):
        pieza = escena.Pieza(110, 'Peón', 'Negra')
        suelta = escena.objeto_pieza(self.config, pieza, casilla='e4')
        sujeta = escena.objeto_pieza(self.config, pieza, efector='end_effector_link', altura_agarre=.13)
        self.assertEqual(suelta.id, sujeta.id)
        self.assertAlmostEqual(suelta.primitives[0].dimensions[0], .06 * .72)
        self.assertGreater(suelta.primitives[0].dimensions[0], sujeta.primitives[0].dimensions[0])
        self.assertEqual(suelta.header.frame_id, 'base_link')
        self.assertEqual(sujeta.header.frame_id, 'end_effector_link')

    def test_contacto_temporal_solo_afecta_a_los_dedos_y_la_pieza_activa(self):
        original = AllowedCollisionMatrix(
            entry_names=['base_link', 'otra_pieza'],
            entry_values=[AllowedCollisionEntry(enabled=[False, True]),
                          AllowedCollisionEntry(enabled=[True, False])])
        matriz = permitir_contacto(original, 'pieza_activa')
        self.assertEqual(list(original.entry_names), ['base_link', 'otra_pieza'])
        activa = matriz.entry_names.index('pieza_activa')
        fila = matriz.entry_values[activa].enabled
        self.assertEqual({nombre for nombre, permitido in zip(matriz.entry_names, fila) if permitido}, set(DEDOS))
        self.assertTrue(matriz.entry_values[0].enabled[1])
        self.assertTrue(all(matriz.entry_values[matriz.entry_names.index(d)].enabled[activa] for d in DEDOS))

    def test_rviz_escucha_el_tema_de_la_escena(self):
        archivo = escena.CONFIG.with_name('brazo.rviz')
        config = yaml.safe_load(archivo.read_text(encoding='utf-8'))
        displays = config['Visualization Manager']['Displays']
        marcador = next(d for d in displays if d['Class'] == 'rviz_default_plugins/MarkerArray')
        self.assertEqual(marcador['Topic']['Value'], '/semillero/escena_virtual')
        self.assertEqual(marcador['Topic']['Durability Policy'], 'Transient Local')

    def test_configuracion_invalida(self):
        # alto 0.2 → casilla de 0.025 m en X, más estrecha que la pieza de 0.03 m.
        for cambio in ({'casilla_pieza': 'j9'}, {'tipo_pieza': 'Desconocida'}, {'color_pieza': []}, {'ancho_tablero_m': -1},
                       {'altura_pieza_m': float('nan')}, {'diametro_pieza_m': .1},
                       {'alto_tablero_m': .2}):
            with self.subTest(cambio=cambio), tempfile.TemporaryDirectory() as carpeta:
                archivo = Path(carpeta)/'escena.json'
                archivo.write_text(json.dumps({**self.config, **cambio}), encoding='utf-8')
                with self.assertRaises(ValueError):
                    escena.cargar_config(archivo)


if __name__ == '__main__':
    unittest.main()
