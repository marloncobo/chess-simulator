"""Partida legal sincronizada con posiciones físicas observadas."""
from concurrent.futures import ThreadPoolExecutor

import chess
import chess.engine


SIMBOLOS_VISION = str.maketrans("rnbqkRNBQK", "tcadrTCADR")


def matriz(board):
    filas = [[""] * 8 for _ in range(8)]
    for casilla, pieza in board.piece_map().items():
        filas[7 - chess.square_rank(casilla)][chess.square_file(casilla)] = (
            pieza.symbol().translate(SIMBOLOS_VISION)
        )
    return tuple(map(tuple, filas))


def coincide(observacion, esperada, anterior=None):
    for fila in range(8):
        for columna in range(8):
            detectada = observacion.tablero[fila][columna]
            pieza = esperada[fila][columna]
            if (fila, columna) in observacion.desconocidas or detectada.startswith("?"):
                if anterior is None or pieza != anterior[fila][columna]:
                    return False
            elif detectada != pieza:
                return False
    return True


class PartidaStockfish:
    def __init__(self, ejecutable, segundos=0.5):
        self.board = chess.Board()
        self.estado = "inicio"
        self.mensaje = "Coloca las piezas en la posición inicial"
        self.ultima_jugada = None
        self._ejecutable = str(ejecutable)
        self._limite = chess.engine.Limit(time=segundos)
        self._hilo = ThreadPoolExecutor(max_workers=1)
        self._motor = None
        self._busqueda = None
        self._candidato = None
        self._ultima_secuencia = -1
        self._antes_motor = None

    @property
    def posicion(self):
        return matriz(self.board)

    def invalidar(self):
        self._candidato = None

    def _estable(self, clave, ahora):
        candidato = self._candidato
        if candidato is None or candidato[0] != clave or ahora - candidato[3] > 2:
            self._candidato = (clave, ahora, 1, ahora)
            return False
        _, inicio, muestras, _ = candidato
        self._candidato = (clave, inicio, muestras + 1, ahora)
        return muestras + 1 >= 3 and ahora - inicio >= 0.6

    def recibir(self, observacion, ahora):
        if observacion.secuencia <= self._ultima_secuencia:
            return
        self._ultima_secuencia = observacion.secuencia
        if self.estado in ("inicio", "colocar"):
            anterior = self._antes_motor if self.estado == "colocar" else None
            if not coincide(observacion, self.posicion, anterior):
                self.invalidar()
            elif self._estable(self.estado, ahora):
                self.invalidar()
                self._turno_jugador()
        elif self.estado == "jugador":
            actual = self.posicion
            candidatas = []
            copia = self.board.copy(stack=False)
            for jugada in self.board.legal_moves:
                copia.push(jugada)
                if coincide(observacion, matriz(copia), actual):
                    candidatas.append(jugada)
                copia.pop()
            if len(candidatas) != 1:
                self.invalidar()
            elif self._estable(candidatas[0], ahora):
                self.invalidar()
                self._aplicar(candidatas[0])
                if not self._terminar():
                    self._buscar()

    def _aplicar(self, jugada):
        self.ultima_jugada = jugada.uci()
        self.board.push(jugada)

    def _turno_jugador(self):
        if not self._terminar():
            self.estado = "jugador"
            self.mensaje = "Tu turno con blancas. Mueve en el tablero físico"

    def _terminar(self):
        resultado = self.board.outcome()
        if resultado is None:
            return False
        self.estado = "fin"
        motivo = {
            chess.Termination.CHECKMATE: "jaque mate",
            chess.Termination.STALEMATE: "ahogado",
            chess.Termination.INSUFFICIENT_MATERIAL: "material insuficiente",
            chess.Termination.SEVENTYFIVE_MOVES: "regla de setenta y cinco movimientos",
            chess.Termination.FIVEFOLD_REPETITION: "quíntuple repetición",
        }
        self.mensaje = f"Fin de partida {resultado.result()} ({motivo[resultado.termination]})"
        return True

    def _buscar(self):
        self.estado = "motor"
        self.mensaje = "Stockfish está pensando"
        self._busqueda = self._hilo.submit(self._jugar, self.board.copy())

    def _jugar(self, board):
        try:
            if self._motor is None:
                self._motor = chess.engine.SimpleEngine.popen_uci([self._ejecutable], timeout=5)
            jugada = self._motor.play(board, self._limite).move
            if jugada not in board.legal_moves:
                raise chess.engine.EngineError("El motor no devolvió una jugada legal")
            return jugada
        except (OSError, chess.engine.EngineError, TimeoutError):
            self._cerrar_motor()
            raise

    def actualizar(self):
        if self._busqueda is None or not self._busqueda.done():
            return
        busqueda, self._busqueda = self._busqueda, None
        try:
            jugada = busqueda.result()
        except (OSError, chess.engine.EngineError, TimeoutError) as error:
            print(f"Error de Stockfish: {error}", flush=True)
            self.estado = "error"
            self.mensaje = "Falló Stockfish. Pulsa E para reintentar"
            return
        self._antes_motor = self.posicion
        self._aplicar(jugada)
        self.estado = "colocar"
        self.mensaje = f"Reproduce {self.ultima_jugada} en el tablero físico"

    def reintentar(self):
        if self.estado == "error":
            self._buscar()

    def _cerrar_motor(self):
        if self._motor is not None:
            self._motor.close()
            self._motor = None

    def cerrar(self):
        self._hilo.submit(self._cerrar_motor)
        self._hilo.shutdown()
