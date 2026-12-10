#!/usr/bin/env python3
"""Conecta el brazo Kinova Gen3 Lite real con un solo comando.

Hace lo mismo que las cuatro terminales de siempre, en una sola:
    T1  ros2 launch kortex_bringup gen3_lite.launch.py        (driver del brazo real)
    T2  ros2 launch kinova_gen3_lite_moveit_config robot.launch.py   (MoveIt)
    T3  rviz2 -d brazo_kinova/config/brazo.rviz                       (ver el brazo)
    T4  python3 -m brazo_kinova.control.mover_xyz                      (ventana XYZ)

Cada programa se ejecuta con ROS cargado (source de /opt/ros/humble y del
workspace) y ROS_DOMAIN_ID. Antes de abrir el siguiente se espera a que el
anterior esté listo. La salida de cada uno se muestra con su etiqueta [T1]…[T4].

Para cerrar todo: Ctrl+C, o cierra la ventana XYZ. Si cualquiera de los
programas termina, se cierran los demás.

Uso, desde la raíz del proyecto:
    python3 -m brazo_kinova.real.conectar_brazo_real
    python3 -m brazo_kinova.real.conectar_brazo_real --ip 192.168.1.10 --dominio 73
    python3 -m brazo_kinova.real.conectar_brazo_real --sin-rviz
"""
import argparse
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import threading
import time

from brazo_kinova.rutas import CONFIG, PROYECTO
ROS_SETUP = Path('/opt/ros/humble/setup.bash')
COLORES = {'T1': '36', 'T2': '35', 'T3': '34', 'T4': '32', '··': '33'}


def argumentos(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--ip', default='192.168.1.10', help='IP del brazo (por defecto 192.168.1.10)')
    parser.add_argument('--dominio', type=int, default=73, help='ROS_DOMAIN_ID (por defecto 73)')
    parser.add_argument('--workspace', type=Path, default=Path.home()/'ros2_ws',
                        help='Workspace con ros2_kortex compilado (por defecto ~/ros2_ws)')
    parser.add_argument('--sin-rviz', action='store_true', help='No abre RViz (T3)')
    parser.add_argument('--sin-gui', action='store_true', help='No abre la ventana XYZ (T4)')
    parser.add_argument('--sin-ping', action='store_true', help='No comprueba la red antes de conectar')
    parser.add_argument('--espera-driver', type=float, default=60, help='Segundos máximos esperando al driver (T1)')
    parser.add_argument('--espera-moveit', type=float, default=90, help='Segundos máximos esperando a MoveIt (T2)')
    args = parser.parse_args(argv)
    if not 0 <= args.dominio <= 232:
        parser.error('--dominio debe estar entre 0 y 232')
    return args


def con_ros(comando, args):
    """Comando de bash con ROS cargado, como las líneas source/export de cada terminal."""
    return ['bash', '-c',
            f'source {shlex.quote(str(ROS_SETUP))} && '
            f'source {shlex.quote(str(args.workspace/"install/setup.bash"))} && '
            f'export ROS_DOMAIN_ID={args.dominio} && exec {comando}']


def decir(etiqueta, texto):
    if sys.stdout.isatty():
        print(f'\033[{COLORES.get(etiqueta, "0")}m[{etiqueta}]\033[0m {texto}', flush=True)
    else:
        print(f'[{etiqueta}] {texto}', flush=True)


class Sesion:
    """Programas iniciados en esta sesión; al cerrar se detienen todos."""

    def __init__(self, args):
        self.args = args
        self.procesos = {}

    def iniciar(self, etiqueta, comando):
        decir('··', f'{etiqueta}: {comando}')
        proceso = subprocess.Popen(con_ros(comando, self.args), cwd=PROYECTO, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                   start_new_session=True, text=True, errors='replace')
        self.procesos[etiqueta] = proceso
        threading.Thread(target=self._mostrar, args=(etiqueta, proceso), daemon=True).start()

    @staticmethod
    def _mostrar(etiqueta, proceso):
        for linea in proceso.stdout:
            decir(etiqueta, linea.rstrip())

    def terminado(self):
        """Etiqueta del primer programa que terminó, o None si todos siguen."""
        return next((e for e, p in self.procesos.items() if p.poll() is not None), None)

    def esperar(self, descripcion, comando, buscado, limite):
        """Repite un comando de ros2 hasta que su salida contenga `buscado`."""
        decir('··', f'Esperando {descripcion} (máximo {limite:.0f} s)…')
        fin = time.monotonic() + limite
        while time.monotonic() < fin:
            caido = self.terminado()
            if caido:
                raise RuntimeError(f'{caido} terminó antes de tiempo; revisa sus mensajes arriba.')
            try:
                salida = subprocess.run(con_ros(comando, self.args), capture_output=True, text=True,
                                        timeout=15).stdout
            except subprocess.TimeoutExpired:
                salida = ''
            if buscado in salida.split():
                decir('··', f'Listo: {descripcion}.')
                return
            time.sleep(2)
        raise RuntimeError(f'No apareció {buscado} en {limite:.0f} s.')

    def cerrar(self):
        vivos = [p for p in self.procesos.values() if p.poll() is None]
        if vivos:
            decir('··', 'Cerrando los programas de esta sesión…')
        # Mismo orden que Ctrl+C en cada terminal; después TERM y KILL si no responden.
        for senal, espera in ((signal.SIGINT, 10), (signal.SIGTERM, 5), (signal.SIGKILL, 2)):
            for p in vivos:
                if p.poll() is None:
                    try:
                        os.killpg(p.pid, senal)
                    except ProcessLookupError:
                        pass
            fin = time.monotonic() + espera
            while time.monotonic() < fin and any(p.poll() is None for p in vivos):
                time.sleep(.2)


def comprobar(args):
    """Fallos que se pueden detectar antes de lanzar nada."""
    for archivo in (ROS_SETUP, args.workspace/'install/setup.bash'):
        if not archivo.is_file():
            raise RuntimeError(f'No existe {archivo}. ¿Está instalado ROS Humble y compilado el workspace? '
                               'Usa --workspace RUTA si está en otro lugar.')
    if args.sin_ping:
        return
    decir('··', f'Comprobando la red con el brazo ({args.ip})…')
    ping = subprocess.run(['ping', '-c', '2', '-W', '2', args.ip], capture_output=True, text=True)
    if ping.returncode != 0:
        raise RuntimeError(f'El brazo no responde al ping en {args.ip}. Revisa el cable Ethernet, que el '
                           'brazo esté encendido y la IP del adaptador. Usa --sin-ping para intentarlo igual.')
    decir('··', 'El brazo responde en la red.')


def _interrumpir(*_):
    raise KeyboardInterrupt


def main(argv=None):
    args = argumentos(argv)
    sesion = Sesion(args)
    # Ctrl+C llega como KeyboardInterrupt; los programas están en otra sesión
    # y no lo reciben directamente: los cierra sesion.cerrar().
    signal.signal(signal.SIGTERM, _interrumpir)
    try:
        comprobar(args)
        decir('··', f'ROS_DOMAIN_ID={args.dominio}, workspace {args.workspace}. Ctrl+C cierra todo.')
        sesion.iniciar('T1', f'ros2 launch kortex_bringup gen3_lite.launch.py '
                             f'robot_ip:={shlex.quote(args.ip)} launch_rviz:=false')
        sesion.esperar('al driver del brazo (/joint_states)', 'ros2 topic list', '/joint_states',
                       args.espera_driver)
        sesion.iniciar('T2', f'ros2 launch kinova_gen3_lite_moveit_config robot.launch.py '
                             f'robot_ip:={shlex.quote(args.ip)} launch_rviz:=false')
        sesion.esperar('a MoveIt (/move_action)', 'ros2 action list', '/move_action', args.espera_moveit)
        if not args.sin_rviz:
            sesion.iniciar('T3', f'rviz2 -d {shlex.quote(str(CONFIG/"brazo.rviz"))}')
        if not args.sin_gui:
            sesion.iniciar('T4', 'python3 -m brazo_kinova.control.mover_xyz')
        decir('··', 'Todo iniciado. Ctrl+C o cerrar la ventana XYZ cierra todo.')
        while True:
            caido = sesion.terminado()
            if caido:
                codigo = sesion.procesos[caido].returncode
                decir('··', f'{caido} terminó (código {codigo}).')
                return 0 if caido == 'T4' and codigo == 0 else 1
            time.sleep(.5)
    except RuntimeError as error:
        decir('··', f'ERROR: {error}')
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        sesion.cerrar()


if __name__ == '__main__':
    raise SystemExit(main())
