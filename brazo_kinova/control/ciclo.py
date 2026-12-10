#!/usr/bin/env python3
"""Ciclo cámara → brazo: toma la pieza de una casilla y la deja en otra.

Lee la detección que guarda la cámara, comprueba que haya una pieza en el
origen y que el destino esté libre, y calcula el agarre en el centro de cada
casilla (conversion.py). Solo mueve el brazo con confirmación explícita.

Uso, con la simulación o el robot conectados en otra terminal:
    python3 -m brazo_kinova.control.ciclo datos/deteccion_brazo.json e4 e5
        solo imprime el plan; el brazo no se mueve (no necesita ROS)
    python3 -m brazo_kinova.control.ciclo datos/deteccion_brazo.json e4 e5 --confirmar
        ejecuta el plan

La detección la escribe la prueba de dos cámaras con --guardar-deteccion:
    {"piezas": [{"tipo", "color", "casilla"}, …], "dudosas": ["c6", …]}
tipo T/C/A/D/R/P y color BLANCA/NEGRA/DUDOSA. También se acepta la lista
de piezas sola (modo de una cámara); sus x_m e y_m no se usan.

Pendiente, sin implementar:
- Las demás piezas detectadas no son obstáculos para MoveIt: el brazo no las
  esquiva. Por eso sube a la altura de aproximación antes de trasladarse.
"""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import time

from brazo_kinova.control import agarre
from brazo_kinova.control.conversion import cargar_base, casilla_a_gui, indices
from brazo_kinova.simulacion.escena_virtual import CONFIG as ESCENA, cargar_config

TIPOS = frozenset('TCADRP')
COLORES = ('BLANCA', 'NEGRA', 'DUDOSA')
CAMPOS = ('tipo', 'color', 'casilla')
ANTIGUA_S = 60   # segundos; más vieja que esto se avisa antes de mover


@dataclass(frozen=True)
class Deteccion:
    piezas: list
    dudosas: frozenset = frozenset()


@dataclass(frozen=True)
class Plan:
    pieza: dict
    destino: str
    pasos: list
    avisos: list
    agarre: dict


def _casilla(valor, contexto):
    try:
        indices(valor)
    except ValueError:
        raise ValueError(f'{contexto}: casilla {valor!r} inválida; use a1…h8.') from None
    return valor


def validar_deteccion(datos):
    """Devuelve la Deteccion validada. Una pieza inválida invalida toda la
    detección: si se descartara, su casilla parecería libre."""
    if isinstance(datos, dict):
        lista, dudosas = datos.get('piezas'), datos.get('dudosas', [])
        if not isinstance(dudosas, list):
            raise ValueError('dudosas debe ser una lista de casillas.')
        dudosas = frozenset(_casilla(c, 'Dudosa') for c in dudosas)
    else:
        lista, dudosas = datos, frozenset()
    if not isinstance(lista, list):
        raise ValueError('La detección debe ser una lista de piezas o un objeto con "piezas".')
    piezas, ocupadas = [], set()
    for i, pieza in enumerate(lista, 1):
        if not isinstance(pieza, dict):
            raise ValueError(f'Pieza {i}: debe ser un objeto.')
        faltan = [c for c in CAMPOS if c not in pieza]
        if faltan:
            raise ValueError(f'Pieza {i}: faltan los campos {", ".join(faltan)}.')
        tipo, color = pieza['tipo'], pieza['color']
        casilla = _casilla(pieza['casilla'], f'Pieza {i}')
        if tipo not in TIPOS:
            raise ValueError(f'Pieza {i}: tipo {tipo!r} inválido; use T, C, A, D, R o P.')
        if color not in COLORES:
            raise ValueError(f'Pieza {i}: color {color!r} inválido; use {", ".join(COLORES)}.')
        if casilla in ocupadas:
            raise ValueError(f'Pieza {i}: hay dos piezas en {casilla}.')
        ocupadas.add(casilla)
        piezas.append({'tipo': tipo, 'color': color, 'casilla': casilla})
    return Deteccion(piezas, dudosas)


def leer_deteccion(ruta):
    return validar_deteccion(json.loads(Path(ruta).read_text(encoding='utf-8')))


def planificar(deteccion, casilla_origen, casilla_destino, escena=None, base=None, datos_agarre=None):
    """Plan de agarre en el centro de la casilla de origen. No mueve nada."""
    escena = escena or cargar_config(ESCENA)
    base = base or cargar_base()
    datos_agarre = datos_agarre or agarre.cargar_agarre()
    _casilla(casilla_origen, 'Origen')
    _casilla(casilla_destino, 'Destino')
    for nombre, casilla in (('origen', casilla_origen), ('destino', casilla_destino)):
        if casilla in deteccion.dudosas:
            raise ValueError(f'La cámara no está segura de lo que hay en {casilla} ({nombre}); '
                             'despeja la vista y espera a que se confirme.')
    pieza = next((p for p in deteccion.piezas if p['casilla'] == casilla_origen), None)
    if pieza is None:
        raise ValueError(f'No hay ninguna pieza detectada en {casilla_origen}.')
    otra = next((p for p in deteccion.piezas if p['casilla'] == casilla_destino), None)
    if otra is not None:
        raise ValueError(f"{casilla_destino} está ocupada por {otra['tipo']} {otra['color']}.")
    pasos = agarre.secuencia(casilla_origen, casilla_destino, escena, base, datos_agarre)
    avisos = []
    if pieza['color'] == 'DUDOSA':
        avisos.append(f"El color de la pieza en {casilla_origen} es DUDOSA: revísala antes de confirmar.")
    return Plan(pieza, casilla_destino, pasos, avisos, datos_agarre)


def imprimir_plan(plan, base=None):
    base = base or cargar_base()
    p = plan.pieza
    print(f"Pieza: {p['tipo']} {p['color']} en {p['casilla']} → {plan.destino}")
    for casilla in (p['casilla'], plan.destino):
        x, z = casilla_a_gui(casilla, base)
        print(f'  centro de {casilla}: X={x:.3f} Z={z:+.3f}')
    for aviso in plan.avisos:
        print(f'⚠ AVISO: {aviso}')
    print('Pasos (coordenadas como en la GUI de mover_xyz):')
    agarre.imprimir_pasos(plan.pasos)


def ejecutar(plan, confirmar=False, brazo=None, pinza=None):
    """Solo mueve con confirmar=True (exactamente True). Devuelve si se ejecutó."""
    imprimir_plan(plan)
    if confirmar is not True:
        print('Sin confirmación: el brazo no se mueve. Usa --confirmar para ejecutar.')
        return False
    if brazo is None or pinza is None:
        raise ValueError('Para ejecutar hace falta el brazo y la pinza conectados.')
    agarre.ejecutar_pasos(brazo, pinza, plan.pasos, plan.agarre)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('deteccion', type=Path, help='JSON con las piezas detectadas')
    parser.add_argument('origen', help='Casilla de la pieza a mover, por ejemplo c3')
    parser.add_argument('destino', help='Casilla de destino, por ejemplo f5')
    parser.add_argument('--confirmar', action='store_true', help='Mueve el brazo (simulado o real); sin esto solo se muestra el plan')
    args = parser.parse_args()
    try:
        plan = planificar(leer_deteccion(args.deteccion), args.origen, args.destino)
        edad = time.time() - args.deteccion.stat().st_mtime
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f'Detección guardada hace {edad:.0f} s ({args.deteccion}).')
    if edad > ANTIGUA_S:
        print(f'⚠ AVISO: la detección tiene más de {ANTIGUA_S} s; ¿sigue abierta la cámara?')
    if not args.confirmar:
        ejecutar(plan)
        return 0
    return agarre.ejecutar_en_ros(lambda brazo, pinza: ejecutar(plan, True, brazo, pinza))


if __name__ == '__main__':
    raise SystemExit(main())
