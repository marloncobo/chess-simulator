#!/usr/bin/env python3
"""Secuencia de agarre y colocación en la simulación (RViz), sin robot físico.

Uso, con la simulación abierta en otra terminal (./simular_brazo.sh --sin-gui):
    python3 brazo_kinova/agarre.py c3 f5             ejecuta la secuencia
    python3 brazo_kinova/agarre.py c3 f5 --mostrar   solo imprime los pasos

Las casillas se convierten a base_link con conversion.py y base_tablero.json.
Alturas, pinza y posición de la base son provisionales (agarre.json).
La pinza abre y cierra, pero el agarre físico no está simulado: la pieza no
se une a la pinza ni cambia de lugar en la escena.

La pieza virtual de escena_virtual.json sigue siendo un obstáculo en MoveIt,
así que origen y destino deben ser casillas vacías. Quitarla de los
obstáculos o unirla a la pinza se hará en una fase posterior.
"""
import argparse
from contextlib import contextmanager
import json
import math
from pathlib import Path
import threading

import rclpy
from action_msgs.msg import GoalStatus
from control_msgs.action import GripperCommand
from rclpy.action import ActionClient
from rclpy.executors import SingleThreadedExecutor
from rclpy.signals import SignalHandlerOptions

from conversion import cargar_base, casilla_a_base, casilla_de_punto, de_camara_a_base
from escena_virtual import CONFIG as ESCENA, cargar_config
from mover_xyz import Brazo, ESPERA_MAX, MENSAJES

AGARRE = Path(__file__).with_name('agarre.json')
PINZA = '/gen3_lite_2f_gripper_controller/gripper_cmd'
RANGO_PINZA = (0.0, 0.96)   # right_finger_bottom_joint en el URDF del Gen3 Lite 2F


def cargar_agarre(ruta=AGARRE):
    datos = json.loads(Path(ruta).read_text(encoding='utf-8'))
    try:
        claves = ('aproximacion_m', 'agarre_m', 'colocacion_m', 'pinza_abierta',
                  'pinza_cerrada', 'fuerza_abrir', 'fuerza_cerrar')
        numeros = [datos[c] for c in claves] + [datos['posicion_segura_base_m'][e] for e in 'xyz']
    except (KeyError, TypeError) as error:
        raise ValueError(f'Falta un valor en agarre.json: {error}') from error
    if not all(not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) for v in numeros):
        raise ValueError('agarre.json: todos los valores deben ser números finitos.')
    if min(datos['agarre_m'], datos['colocacion_m']) <= 0:
        raise ValueError('Agarre y colocación deben quedar sobre el tablero.')
    if datos['aproximacion_m'] <= max(datos['agarre_m'], datos['colocacion_m']):
        raise ValueError('La aproximación debe estar por encima del agarre y la colocación.')
    for clave in ('pinza_abierta', 'pinza_cerrada'):
        if not RANGO_PINZA[0] <= datos[clave] <= RANGO_PINZA[1]:
            raise ValueError(f'{clave} fuera del rango del URDF {RANGO_PINZA}.')
    if datos['fuerza_abrir'] <= 0 or datos['fuerza_cerrar'] <= 0:
        raise ValueError('Las fuerzas de la pinza deben ser positivas.')
    return datos


def secuencia(origen, destino, escena, base, agarre, origen_cam=None):
    """Pasos a→h como (letra, descripción, tipo, valor); tipo: preparar, mover o pinza.

    Sin origen_cam se agarra en el centro de la casilla de origen. Con
    origen_cam=(x_m, y_m), en metros desde a8, se agarra en ese punto detectado,
    que debe caer dentro de la casilla de origen.
    """
    if origen == destino:
        raise ValueError('Origen y destino deben ser casillas distintas.')
    if escena['casilla_pieza'] in (origen, destino):
        # La pieza se manejará en una fase posterior; por ahora solo casillas vacías.
        raise ValueError(f"{escena['casilla_pieza']} tiene la pieza virtual, que es un obstáculo "
                         'en MoveIt. Usa casillas vacías.')
    ancho, alto = escena['ancho_tablero_m'], escena['alto_tablero_m']

    def punto(casilla, altura):
        return casilla_a_base(casilla, base, ancho, alto, altura)

    if origen_cam is None:
        def tomar(altura):
            return punto(origen, altura)
    else:
        x_cam, y_cam = origen_cam
        casilla = casilla_de_punto(x_cam, y_cam, ancho, alto)
        if casilla != origen:
            raise ValueError(f'El punto detectado ({x_cam:.4f}, {y_cam:.4f}) m cae en {casilla}, '
                             f'no en {origen}.')

        def tomar(altura):
            return de_camara_a_base(x_cam, y_cam, base, ancho, alto, altura)

    arriba, segura = agarre['aproximacion_m'], agarre['posicion_segura_base_m']
    return [
        ('a', f'preparar pinza hacia abajo sobre {origen}', 'preparar', tomar(arriba)),
        ('a', 'abrir pinza', 'pinza', 'abrir'),
        ('b', f'bajar a la altura de agarre en {origen}', 'mover', tomar(agarre['agarre_m'])),
        ('c', 'cerrar pinza', 'pinza', 'cerrar'),
        ('d', f'subir a la aproximación en {origen}', 'mover', tomar(arriba)),
        ('e', f'ir a {destino} a la altura de aproximación', 'mover', punto(destino, arriba)),
        ('f', f'bajar a la altura de colocación en {destino}', 'mover', punto(destino, agarre['colocacion_m'])),
        ('g', 'abrir pinza', 'pinza', 'abrir'),
        ('h', f'subir a la aproximación en {destino}', 'mover', punto(destino, arriba)),
        ('h', 'volver a la posición segura', 'mover', (segura['x'], segura['y'], segura['z'])),
    ]


def mover(brazo, punto, preparar):
    """Llama a Brazo.mover y espera su resultado; lanza RuntimeError si falla."""
    terminado, caja = threading.Event(), {}

    def fin(codigo):
        caja['codigo'] = codigo
        terminado.set()

    brazo.mover(*punto, fin, preparar=preparar)
    if not terminado.wait(ESPERA_MAX):
        brazo.cancelar()
        terminado.wait(10)
        raise RuntimeError('Tiempo agotado; se pidió cancelar el movimiento.')
    codigo = caja['codigo']
    if codigo == 1:
        return
    if codigo is None:
        raise RuntimeError('MoveIt rechazó la orden.')
    raise RuntimeError(codigo if isinstance(codigo, str) else MENSAJES.get(codigo, f'MoveIt devolvió {codigo}.'))


def mover_pinza(cliente, posicion, fuerza):
    """Envía la meta a la pinza y espera el resultado; lanza RuntimeError si falla."""
    meta = GripperCommand.Goal()
    meta.command.position, meta.command.max_effort = float(posicion), float(fuerza)
    terminado, caja = threading.Event(), {}

    def resultado(futuro):
        caja['estado'] = futuro.result().status
        caja['resultado'] = futuro.result().result
        terminado.set()

    def aceptada(futuro):
        manejador = futuro.result()
        if manejador is None or not manejador.accepted:
            caja['estado'] = None
            terminado.set()
            return
        manejador.get_result_async().add_done_callback(resultado)

    cliente.send_goal_async(meta).add_done_callback(aceptada)
    if not terminado.wait(15):
        raise RuntimeError('La pinza no respondió en 15 s.')
    if caja['estado'] != GoalStatus.STATUS_SUCCEEDED:
        raise RuntimeError(f"La pinza no terminó la orden (estado {caja['estado']}).")
    return caja['resultado']


class PasoFallido(RuntimeError):
    def __init__(self, letra, motivo):
        super().__init__(f'Paso {letra} falló: {motivo}')
        self.letra = letra


def ejecutar_pasos(brazo, pinza, pasos, agarre):
    """Ejecuta los pasos en orden; el primero que falla lanza PasoFallido."""
    for letra, texto, tipo, valor in pasos:
        print(f'{letra}) {texto}...', flush=True)
        try:
            if tipo == 'pinza':
                abrir = valor == 'abrir'
                r = mover_pinza(pinza, agarre['pinza_abierta' if abrir else 'pinza_cerrada'],
                                agarre['fuerza_abrir' if abrir else 'fuerza_cerrar'])
                print(f'   pinza en {r.position:.3f} (llegó: {r.reached_goal}, frenada: {r.stalled})')
            else:
                mover(brazo, valor, preparar=(tipo == 'preparar'))
                print('   listo')
        except RuntimeError as error:
            raise PasoFallido(letra, error) from error


@contextmanager
def sesion_ros():
    """Brazo y cliente de la pinza listos; al salir cancela y cierra ROS."""
    # Sin el manejador de rclpy, Ctrl+C llega como KeyboardInterrupt y el
    # bloque finally pide cancelar el movimiento antes de cerrar ROS.
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    brazo = Brazo()
    pinza = ActionClient(brazo, GripperCommand, PINZA)
    executor = SingleThreadedExecutor()
    executor.add_node(brazo)
    hilo = threading.Thread(target=executor.spin, daemon=True)
    hilo.start()
    try:
        espera = threading.Event()
        for _ in range(60):
            if brazo.listo():
                break
            espera.wait(1)
        else:
            raise RuntimeError('MoveIt no responde. Lanza ./simular_brazo.sh primero.')
        if not pinza.wait_for_server(timeout_sec=10):
            raise RuntimeError(f'No aparece el action server de la pinza ({PINZA}).')
        yield brazo, pinza
    finally:
        brazo.cerrando = True
        brazo.cancelar()
        executor.shutdown()
        hilo.join(timeout=2.0)
        brazo.destroy_node()
        rclpy.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('origen', help='Casilla de origen, por ejemplo c3')
    parser.add_argument('destino', help='Casilla de destino, por ejemplo f5')
    parser.add_argument('--mostrar', action='store_true', help='Solo imprime los pasos; no conecta con ROS')
    parser.add_argument('--agarre', type=Path, default=AGARRE)
    args = parser.parse_args()
    try:
        agarre = cargar_agarre(args.agarre)
        pasos = secuencia(args.origen, args.destino, cargar_config(ESCENA), cargar_base(), agarre)
    except ValueError as error:
        parser.error(str(error))

    print('PROVISIONAL: base, alturas y pinza sin medir. Agarre físico no simulado.')
    for letra, texto, tipo, valor in pasos:
        detalle = f'({valor[0]:.4f}, {valor[1]:.4f}, {valor[2]:.4f})' if tipo != 'pinza' else valor
        print(f'  {letra}) {texto}: {detalle}')
    if args.mostrar:
        return 0
    return ejecutar_en_ros(lambda brazo, pinza: ejecutar_pasos(brazo, pinza, pasos, agarre))


def ejecutar_en_ros(tarea):
    """Abre la sesión ROS, ejecuta tarea(brazo, pinza) e informa; devuelve el código de salida."""
    try:
        with sesion_ros() as (brazo, pinza):
            tarea(brazo, pinza)
            print('Secuencia completa en simulación. El agarre físico no está simulado.')
        return 0
    except PasoFallido as error:
        print(f'{error} Secuencia detenida.')
        return 1
    except RuntimeError as error:
        print(f'Paso - falló: {error} Secuencia detenida.')
        return 1
    except KeyboardInterrupt:
        print('Interrumpido; se pidió cancelar el movimiento.')
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
