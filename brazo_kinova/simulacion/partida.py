"""Partida sin cámaras. La GUI confirma cada ciclo completo de MoveIt."""
import chess

from chess_simulator.partida_stockfish import PartidaStockfish

TIPOS = ("", "Peón", "Caballo", "Alfil", "Torre", "Dama", "Rey")


def inventario(board):
    return {chess.square_name(c): (TIPOS[p.piece_type], "Blanca" if p.color else "Negra")
            for c, p in board.piece_map().items()}


def iniciales():
    return [dict(casilla=c, tipo=t, color=k) for c, (t, k) in inventario(chess.Board()).items()]


class PartidaSimulada(PartidaStockfish):
    def verificar(self, tablero, board):
        actual = {c: (p.tipo, p.color) for c, p in tablero.piezas.items()}
        if tablero.en_pinza is not None or actual != inventario(board):
            raise ValueError("La escena no coincide con la partida. Reinicia la simulación.")

    def iniciar(self, tablero):
        self.verificar(tablero, self.board)
        self._turno_jugador()

    def _turno_jugador(self):
        super()._turno_jugador()
        if self.estado == "jugador":
            self.mensaje = "Blancas. Indica origen y destino y pulsa Mover."

    def preparar(self, tablero, uci):
        if self.estado not in ("jugador", "colocar"):
            raise ValueError("Hay un turno pendiente.")
        previa = self.board.copy(stack=False)
        if self.estado == "colocar":
            if uci != self.ultima_jugada:
                raise ValueError("Respuesta del motor incorrecta.")
            previa = self.board.copy()
            previa.pop()
        self.verificar(tablero, previa)
        mov = previa.parse_uci(uci)
        if not mov or mov.promotion or previa.is_castling(mov):
            raise ValueError("Se requiere un traslado simple, sin enroque ni promoción.")
        origen, destino = uci[:2], uci[2:4]
        captura = destino if previa.is_capture(mov) else None
        if previa.is_en_passant(mov):
            captura = destino[0] + origen[1]
        self.blancas = previa.turn
        self.pendiente = mov
        self.estado = "traslado"
        return origen, destino, captura

    def confirmar(self, tablero):
        if self.estado != "traslado":
            raise ValueError("No hay traslado pendiente.")
        if self.blancas:
            posterior = self.board.copy(stack=False)
            posterior.push(self.pendiente)
            self.verificar(tablero, posterior)
            self._aplicar(self.pendiente)
            if not self._terminar():
                self._buscar()
        else:
            self.verificar(tablero, self.board)
            self._turno_jugador()
