#!/usr/bin/env python3
"""Ciclo cámara → brazo en la simulación (RViz), sin robot físico.

Lee una detección, planifica el agarre en la posición detectada y solo mueve
el brazo simulado con confirmación explícita.

Uso, con la simulación abierta en otra terminal (./simular_brazo.sh --sin-gui):
    python3 brazo_kinova/ciclo.py brazo_kinova/deteccion_ejemplo.json c3 f5
        solo imprime el plan; el brazo no se mueve
    python3 brazo_kinova/ciclo.py brazo_kinova/deteccion_ejemplo.json c3 f5 --confirmar
        ejecuta el plan en la simulación

La detección es una lista JSON de piezas {"tipo", "color", "casilla", "x_m", "y_m"}:
tipo T/C/A/D/R/P, color BLANCA/NEGRA/DUDOSA y (x_m, y_m) en metros desde a8,
X hacia h8 e Y hacia a1, como TableroFisico.a_metros.

Pendiente, sin implementar:
- Las demás piezas detectadas no son obstáculos para MoveIt: el brazo no las
  esquiva. En la simulación no importa; con piezas reales sí.
- La cámara en vivo todavía no escribe este JSON.
"""
import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path

import agarre
from conversion import cargar_base, casilla_de_punto, centro_casilla_camara
from escena_virtual import CONFIG as ESCENA, cargar_config

TIPOS = frozenset('TCADRP')
COLORES = ('BLANCA', 'NEGRA', 'DUDOSA')
CAMPOS = ('tipo', 'color', 'casilla', 'x_m', 'y_m')


@dataclass(frozen=True)
class Plan:
    pieza: dict
    pasos: list
    avisos: list
    agarre: dict


def validar_deteccion(datos, ancho_m, alto_m):
    """Devuelve la lista de piezas validada. Una pieza inválida invalida toda la
    detección: si se descartara, su casilla parecería libre."""
    if not isinstance(datos, list):
        raise ValueError('La detección debe ser una lista de piezas.')
    piezas, ocupadas = [], set()
    for i, pieza in enumerate(datos, 1):
        if not isinstance(pieza, dict):
            raise ValueError(f'Pieza {i}: debe ser un objeto.')
        faltan = [c for c in CAMPOS if c not in pieza]
        if faltan:
            raise ValueError(f'Pieza {i}: faltan los campos {", ".join(faltan)}.')
        tipo, color, casilla = pieza['tipo'], pieza['color'], pieza['casilla']
        if tipo not in TIPOS:
            raise ValueError(f'Pieza {i}: tipo {tipo!r} inválido; use T, C, A, D, R o P.')
        if color not in COLORES:
            raise ValueError(f'Pieza {i}: color {color!r} inválido; use {", ".join(COLORES)}.')
        try:
            centro_casilla_camara(casilla, ancho_m, alto_m)
        except ValueError:
            raise ValueError(f'Pieza {i}: casilla {casilla!r} inválida; use a1…h8.') from None
        x, y = pieza['x_m'], pieza['y_m']
        if not all(not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) for v in (x, y)):
            raise ValueError(f'Pieza {i} en {casilla}: x_m e y_m deben ser números finitos.')
        if not (0 <= x <= ancho_m and 0 <= y <= alto_m):
            raise ValueError(f'Pieza {i} en {casilla}: ({x}, {y}) m está fuera del tablero '
                             f'{ancho_m} × {alto_m} m.')
        real = casilla_de_punto(x, y, ancho_m, alto_m)
        if real != casilla:
            raise ValueError(f'Pieza {i}: el punto detectado ({x:.4f}, {y:.4f}) m cae en {real}, '
                             f'no en {casilla}. Se rechaza; no se usa el centro como respaldo.')
        if casilla in ocupadas:
            raise ValueError(f'Pieza {i}: hay dos piezas en {casilla}.')
        ocupadas.add(casilla)
        piezas.append({'tipo': tipo, 'color': color, 'casilla': casilla, 'x_m': float(x), 'y_m': float(y)})
    return piezas


def leer_deteccion(ruta, escena=None):
    escena = escena or cargar_config(ESCENA)
    datos = json.loads(Path(ruta).read_text(encoding='utf-8'))
    return validar_deteccion(datos, escena['ancho_tablero_m'], escena['alto_tablero_m'])


def planificar(deteccion, casilla_origen, casilla_destino, escena=None, base=None, datos_agarre=None):
    """Plan de agarre en la posición detectada. No mueve nada."""
    escena = escena or cargar_config(ESCENA)
    base = base or cargar_base()
    datos_agarre = datos_agarre or agarre.cargar_agarre()
    for nombre, casilla in (('origen', casilla_origen), ('destino', casilla_destino)):
        try:
            centro_casilla_camara(casilla, escena['ancho_tablero_m'], escena['alto_tablero_m'])
        except ValueError:
            raise ValueError(f'Casilla de {nombre} {casilla!r} fuera del tablero; use a1…h8.') from None
    pieza = next((p for p in deteccion if p['casilla'] == casilla_origen), None)
    if pieza is None:
        raise ValueError(f'No hay ninguna pieza detectada en {casilla_origen}.')
    otra = next((p for p in deteccion if p['casilla'] == casilla_destino), None)
    if otra is not None:
        raise ValueError(f"{casilla_destino} está ocupada por {otra['tipo']} {otra['color']}.")
    pasos = agarre.secuencia(casilla_origen, casilla_destino, escena, base, datos_agarre,
                             origen_cam=(pieza['x_m'], pieza['y_m']))
    avisos = []
    if pieza['color'] == 'DUDOSA':
        avisos.append(f"El color de la pieza en {casilla_origen} es DUDOSA: revísala antes de confirmar.")
    return Plan(pieza, pasos, avisos, datos_agarre)


def imprimir_plan(plan):
    p = plan.pieza
    print('PROVISIONAL: base, alturas y pinza sin medir. Agarre físico no simulado.')
    print(f"Pieza: {p['tipo']} {p['color']} en {p['casilla']}, detectada en "
          f"({p['x_m']:.4f}, {p['y_m']:.4f}) m desde a8.")
    for aviso in plan.avisos:
        print(f'⚠ AVISO: {aviso}')
    for letra, texto, tipo, valor in plan.pasos:
        detalle = f'({valor[0]:.4f}, {valor[1]:.4f}, {valor[2]:.4f})' if tipo != 'pinza' else valor
        print(f'  {letra}) {texto}: {detalle}')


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
    parser.add_argument('--confirmar', action='store_true', help='Mueve el brazo simulado; sin esto solo se muestra el plan')
    args = parser.parse_args()
    try:
        plan = planificar(leer_deteccion(args.deteccion), args.origen, args.destino)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if not args.confirmar:
        ejecutar(plan)
        return 0
    return agarre.ejecutar_en_ros(lambda brazo, pinza: ejecutar(plan, True, brazo, pinza))


if __name__ == '__main__':
    raise SystemExit(main())
