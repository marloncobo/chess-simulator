# Stockfish

## Partida con dos cámaras

Prepara el [entorno](entorno.md) y cambia `C:\ruta\stockfish.exe` por la ruta a tu ejecutable.

**Dos cámaras locales**

```powershell
.\.venv\Scripts\python.exe -m herramientas.probar_dos_camaras --sources 0 1 --detectar --stockfish "C:\ruta\stockfish.exe"
```

**Webcam e iPhone**

Inicia el [puente del iPhone](camaras.md#webcam-e-iphone) en otra terminal y deja activa la transmisión.

```powershell
.\.venv\Scripts\python.exe -m herramientas.probar_dos_camaras --sources 1 http://127.0.0.1:5002/stream --detectar --stockfish "C:\ruta\stockfish.exe"
```

**Con pesos nuevos de segmentación**

Agrega `--modelo` al comando de la partida. El peso predeterminado es `modelos/bestnano.pt`.

```powershell
.\.venv\Scripts\python.exe -m herramientas.probar_dos_camaras --sources 1 http://127.0.0.1:5002/stream --detectar --stockfish "C:\ruta\stockfish.exe" --modelo "C:\ruta\best.pt"
```

En la ventana de cámaras, pulsa **L** para cargar la calibración o **1** y **2** para calibrar. Coloca las 32 piezas y espera a que Pygame indique **Tu turno con blancas**. Haz una jugada física y reproduce en el tablero físico la respuesta resaltada por Stockfish. La detección de esa respuesta habilita el turno siguiente.

En una promoción, la última letra de la jugada UCI indica la pieza a colocar (`q` dama, `r` torre, `b` alfil, `n` caballo). Pulsa **E** para reintentar si falla el motor. **Esc** cierra la sesión.

## Probar los turnos sin cámaras

Esta prueba simula tanto las observaciones del tablero como la respuesta del motor.

```powershell
.\.venv\Scripts\python.exe -m unittest -v tests.test_partida_stockfish
```

## Probar el ejecutable real sin cámaras

Ajusta la ruta y pega el bloque completo en PowerShell. La prueba envía la posición tras `e2e4` al motor por UCI y comprueba la legalidad de la respuesta.

```powershell
$env:STOCKFISH_EXE = "C:\Users\Usuario\Desktop\stockfish\stockfish-windows-x86-64-universal.exe"
@'
import os
import chess
import chess.engine

board = chess.Board()
board.push_uci("e2e4")
with chess.engine.SimpleEngine.popen_uci([os.environ["STOCKFISH_EXE"]]) as engine:
    move = engine.play(board, chess.engine.Limit(time=0.5)).move
    if move not in board.legal_moves:
        raise RuntimeError("Stockfish no devolvió una jugada legal")
    print("Stockfish respondió:", move.uci())
'@ | .\.venv\Scripts\python.exe -
```
