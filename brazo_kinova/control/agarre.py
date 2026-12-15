#!/usr/bin/env python3
"""Secuencia de agarre y colocación: de una casilla a otra.

Uso, con la simulación abierta en otra terminal (bash brazo_kinova/simular_brazo.sh --sin-gui):
    python3 -m brazo_kinova.control.agarre c3 f5             ejecuta la secuencia
    python3 -m brazo_kinova.control.agarre c3 f5 --mostrar   solo imprime los pasos (sin ROS)

Cada casilla se convierte a coordenadas del brazo con conversion.py y la
referencia medida de base_tablero.json. Siempre se va al centro de la casilla.
Las alturas (agarre.json) son la Y de la GUI de mover_xyz.py.

En la simulación la pinza abre y cierra, pero el agarre físico no está
simulado: la pieza no se une a la pinza ni cambia de lugar en la escena.
La pieza virtual de escena_virtual.json es un obstáculo en MoveIt, así que
origen y destino deben ser otras casillas.
"""
import argparse
from contextlib import contextmanager
import json
import math
from pathlib import Path
import threading

from brazo_kinova.control.conversion import cargar_base, casilla_a_base
from brazo_kinova.simulacion.escena_virtual import CONFIG as ESCENA, cargar_config
from brazo_kinova.rutas import CONFIG

# Los módulos de ROS se importan solo al mover el brazo: planificar y mostrar
# los pasos funciona sin ROS.
AGARRE = CONFIG / 'agarre.json'
PINZA = '/gen3_lite_2f_gripper_controller/gripper_cmd'
RANGO_PINZA = (0.0, 0.96)   # right_finger_bottom_joint en el URDF del Gen3 Lite 2F
# Y de la GUI admitida. Ningún punto de la secuencia puede quedar por debajo de
# ALTURA_MINIMA_Y: más abajo el brazo baja demasiado en el robot real.
ALTURA_MINIMA_Y = 0.13
RANGO_ALTURA = (ALTURA_MINIMA_Y, 0.60)


def cargar_agarre(ruta=AGARRE):
    datos = json.loads(Path(ruta).read_text(encoding='utf-8'))
    try:
        claves = ('aproximacion_y', 'agarre_y', 'colocacion_y', 'pinza_abierta',
                  'pinza_cerrada', 'fuerza_abrir', 'fuerza_cerrar')
        numeros = [datos[c] for c in claves] + [datos['posicion_segura_base_m'][e] for e in 'xyz']
    except (KeyError, TypeError) as error:
        raise ValueError(f'Falta un valor en agarre.json: {error}') from error
    if not all(not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) for v in numeros):
        raise ValueError('agarre.json: todos los valores deben ser números finitos.')
    for clave in ('aproximacion_y', 'agarre_y', 'colocacion_y'):
        if datos[clave] < ALTURA_MINIMA_Y:
            raise ValueError(f'{clave} = {datos[clave]} está por debajo de la altura mínima '
                             f'permitida (Y = {ALTURA_MINIMA_Y}).')
        if datos[clave] > RANGO_ALTURA[1]:
            raise ValueError(f'{clave} fuera del rango admitido {RANGO_ALTURA} m.')
    if datos['posicion_segura_base_m']['z'] < ALTURA_MINIMA_Y:
        raise ValueError(f'La posición segura está por debajo de la altura mínima (Y = {ALTURA_MINIMA_Y}).')
    if datos['aproximacion_y'] <= max(datos['agarre_y'], datos['colocacion_y']):
        raise ValueError('La aproximación debe estar por encima del agarre y la colocación.')
    for clave in ('pinza_abierta', 'pinza_cerrada'):
        if not RANGO_PINZA[0] <= datos[clave] <= RANGO_PINZA[1]:
            raise ValueError(f'{clave} fuera del rango del URDF {RANGO_PINZA}.')
    if datos['fuerza_abrir'] <= 0 or datos['fuerza_cerrar'] <= 0:
        raise ValueError('Las fuerzas de la pinza deben ser positivas.')
    return datos


def secuencia(origen, destino, escena, base, agarre):
    """Pasos a→h como (letra, descripción, tipo, valor); tipo: preparar, mover o pinza.

    Los puntos están en base_link (x, y, z), lo que recibe Brazo.mover, sobre el
    centro de cada casilla.
    """
    if origen == destino:
        raise ValueError('Origen y destino deben ser casillas distintas.')
    for nombre, casilla in (('origen', origen), ('destino', destino)):
        try:
            casilla_a_base(casilla, base, 0.0)
        except ValueError:
            raise ValueError(f'Casilla de {nombre} {casilla!r} inválida; use a1…h8.') from None
    ocupadas = {p['casilla'] for p in escena.get('piezas', [])}
    ocupadas.add(escena.get('casilla_pieza'))
    for casilla in (origen, destino):
        if casilla in ocupadas:
            raise ValueError(f"{casilla} tiene la pieza virtual, que es un obstáculo "
                             "en MoveIt. Usa otra casilla.")

    def punto(casilla, clave):
        return casilla_a_base(casilla, base, agarre[clave])

    segura = agarre['posicion_segura_base_m']
    pasos = [
        ('a', f'preparar pinza hacia abajo sobre {origen}', 'preparar', punto(origen, 'aproximacion_y')),
        ('a', 'abrir pinza', 'pinza', 'abrir'),
        ('b', f'bajar a la altura de agarre en {origen}', 'mover', punto(origen, 'agarre_y')),
        ('c', 'cerrar pinza', 'pinza', 'cerrar'),
        ('d', f'subir a la aproximación en {origen}', 'mover', punto(origen, 'aproximacion_y')),
        ('e', f'ir a {destino} a la altura de aproximación', 'mover', punto(destino, 'aproximacion_y')),
        ('f', f'bajar a la altura de colocación en {destino}', 'mover', punto(destino, 'colocacion_y')),
        ('g', 'abrir pinza', 'pinza', 'abrir'),
        ('h', f'subir a la aproximación en {destino}', 'mover', punto(destino, 'aproximacion_y')),
        ('h', 'volver a la posición segura', 'mover', (segura['x'], segura['y'], segura['z'])),
    ]
    # Última barrera antes del brazo: la altura es z en base_link (Y de la GUI).
    for letra, texto, tipo, valor in pasos:
        if tipo != 'pinza' and valor[2] < ALTURA_MINIMA_Y - 1e-9:
            raise ValueError(f'Paso {letra} ({texto}) bajaría a Y = {valor[2]:.3f}, por debajo de '
                             f'la altura mínima permitida (Y = {ALTURA_MINIMA_Y}).')
    return pasos


def formato_punto(valor):
    """Punto de base_link como lo escribe la GUI: X adelante, Y altura, Z lateral."""
    x, y, z = valor
    return f'X={x:.3f} Y={z:.3f} Z={y:+.3f}'


def imprimir_pasos(pasos):
    for letra, texto, tipo, valor in pasos:
        print(f'  {letra}) {texto}: {formato_punto(valor) if tipo != "pinza" else valor}')


def mover(brazo, punto, preparar):
    """Llama a Brazo.mover y espera su resultado; lanza RuntimeError si falla."""
    from brazo_kinova.control.mover_xyz import ESPERA_MAX, MENSAJES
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
    from action_msgs.msg import GoalStatus
    from control_msgs.action import GripperCommand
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
    import rclpy
    from control_msgs.action import GripperCommand
    from rclpy.action import ActionClient
    from rclpy.executors import SingleThreadedExecutor
    from rclpy.signals import SignalHandlerOptions
    from brazo_kinova.control.mover_xyz import Brazo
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
            raise RuntimeError('MoveIt no responde. Lanza bash brazo_kinova/simular_brazo.sh primero.')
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

    print(f'De {args.origen} a {args.destino}. Coordenadas como en la GUI de mover_xyz:')
    imprimir_pasos(pasos)
    if args.mostrar:
        return 0
    return ejecutar_en_ros(lambda brazo, pinza: ejecutar_pasos(brazo, pinza, pasos, agarre))


def ejecutar_en_ros(tarea):
    """Abre la sesión ROS, ejecuta tarea(brazo, pinza) e informa; devuelve el código de salida."""
    try:
        with sesion_ros() as (brazo, pinza):
            tarea(brazo, pinza)
            print('Secuencia completa.')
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
