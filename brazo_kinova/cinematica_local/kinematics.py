"""
Cinematica directa e inversa (numerica) del Kinova Gen3 Lite via parametros
Denavit-Hartenberg clasicos oficiales de Kinova (User Guide, Table 50, p.135:
"Guidance for advanced users" > "Denavit-Hartenberg (DH) parameters").

Convencion (la misma que usa el manual):
    i-1_T_i = Rz(theta_i) * Tz(d_i) * Tx(a_i) * Rx(alpha_i)

El frame final (tras la articulacion 6) es el TCP ("O_tool" en el manual):
incluye el largo del gripper, ~130mm mas alla del flange mecanico
(end_effector_link del URDF). Validado numericamente contra la cinematica
directa exacta del URDF: la orientacion coincide (~1e-5 rad) y la posicion
difiere solo por ese offset constante de herramienta a lo largo de z.

La IK es numerica (Levenberg-Marquardt / damped least squares) porque esta
muneca tiene offsets (d5=57mm, d6=235mm) y alpha6=0: no es una muneca
esferica de libro de texto (los ejes 4,5,6 no se cruzan todos en un unico
punto), asi que no hay forma cerrada simple de 3+3 grados de libertad.
"""
import numpy as np

# (alpha, a[m], d[m], theta_offset[rad]) -- Kinova Gen3 Lite, Table 50
DH_TABLE = [
    dict(alpha=np.pi / 2, a=0.0,   d=0.1283 + 0.1150, off=0.0),
    dict(alpha=np.pi,     a=0.280, d=0.030,            off=np.pi / 2),
    dict(alpha=np.pi / 2, a=0.0,   d=0.020,            off=np.pi / 2),
    dict(alpha=np.pi / 2, a=0.0,   d=0.1400 + 0.1050,  off=np.pi / 2),
    dict(alpha=np.pi / 2, a=0.0,   d=0.0285 + 0.0285,  off=np.pi),
    dict(alpha=0.0,       a=0.0,   d=0.1050 + 0.1300,  off=np.pi / 2),
]

# limites articulares reales (rad), tomados de gen3_lite_macro.xacro
JOINT_LIMITS = [
    (-2.68, 2.68),
    (-2.61, 2.61),
    (-2.61, 2.61),
    (-2.60, 2.60),
    (-2.53, 2.53),
    (-2.60, 2.60),
]


def _dh_matrix(alpha, a, d, theta):
    ca, sa = np.cos(alpha), np.sin(alpha)
    ct, st = np.cos(theta), np.sin(theta)
    return np.array([
        [ct, -ca * st,  sa * st, a * ct],
        [st,  ca * ct, -sa * ct, a * st],
        [0,   sa,       ca,      d],
        [0,   0,        0,       1],
    ])


def fk_chain(q):
    """Lista de transformadas homogeneas acumuladas [T01, T02, ..., T06] en frame base."""
    transforms = []
    M = np.eye(4)
    for j, qi in zip(DH_TABLE, q):
        theta = qi + j['off']
        M = M @ _dh_matrix(j['alpha'], j['a'], j['d'], theta)
        transforms.append(M.copy())
    return transforms


def fk(q):
    """Pose homogenea 4x4 del TCP (base_link -> punta de la herramienta)."""
    return fk_chain(q)[-1]


def jacobian(q):
    """Jacobiano geometrico 6x6 (3 lineal + 3 angular) en frame base."""
    transforms = fk_chain(q)
    p_tool = transforms[-1][:3, 3]
    J = np.zeros((6, 6))
    z_prev = np.array([0.0, 0.0, 1.0])
    p_prev = np.array([0.0, 0.0, 0.0])
    for i in range(6):
        J[:3, i] = np.cross(z_prev, p_tool - p_prev)
        J[3:, i] = z_prev
        z_prev = transforms[i][:3, 2]
        p_prev = transforms[i][:3, 3]
    return J


def _rot_error(R_target, R_current):
    """Vector axis-angle que lleva R_current -> R_target."""
    R_err = R_target @ R_current.T
    cos_angle = np.clip((np.trace(R_err) - 1.0) / 2.0, -1.0, 1.0)
    angle = np.arccos(cos_angle)
    if angle < 1e-8:
        return np.zeros(3)
    axis = np.array([
        R_err[2, 1] - R_err[1, 2],
        R_err[0, 2] - R_err[2, 0],
        R_err[1, 0] - R_err[0, 1],
    ]) / (2.0 * np.sin(angle))
    return axis * angle


def _clamp(q):
    return np.array([np.clip(qi, lo, hi) for qi, (lo, hi) in zip(q, JOINT_LIMITS)])


def _pose_error(q, p_target, R_target):
    """R_target=None -> solo error de posicion (orientacion libre)."""
    T = fk(q)
    if R_target is None:
        return p_target - T[:3, 3]
    return np.concatenate([p_target - T[:3, 3], _rot_error(R_target, T[:3, :3])])


def _solve_from_seed(seed, p_target, R_target, max_iters, tol, max_step=0.3):
    """LM con amortiguamiento adaptativo y recorte del paso (evita overshoot
    cerca de singularidades). No recorta limites en cada iteracion para no
    quedar atascado contra una cota mientras aun esta lejos de converger."""
    n = 3 if R_target is None else 6
    q = seed.copy()
    err = _pose_error(q, p_target, R_target)
    err_norm = np.linalg.norm(err)
    lam = 1e-2
    stall = 0
    for _ in range(max_iters):
        if err_norm < tol:
            break
        J = jacobian(q)
        if R_target is None:
            J = J[:3, :]
        JJt = J @ J.T + (lam ** 2) * np.eye(n)
        dq = J.T @ np.linalg.solve(JJt, err)
        step_norm = np.linalg.norm(dq)
        if step_norm > max_step:
            dq = dq * (max_step / step_norm)
        q_new = q + dq
        err_new = _pose_error(q_new, p_target, R_target)
        err_new_norm = np.linalg.norm(err_new)
        if err_new_norm < err_norm:
            q, err, err_norm = q_new, err_new, err_new_norm
            lam = max(lam * 0.7, 1e-6)
            stall = 0
        else:
            lam = min(lam * 2.5, 1e8)
            stall += 1
            if stall > 40:
                break
    return q, err_norm


def inverse_kinematics(p_target, R_target, q0=None, max_iters=800, tol=1e-8,
                        n_restarts=25, rng=None, max_restarts=400,
                        accept_tol=1e-6):
    """
    Cinematica inversa numerica (Levenberg-Marquardt) sobre la FK del DH.

    Estrategia: resuelve desde una semilla, recorta el resultado a los limites
    articulares y mide el error DESPUES de recortar. Si ese error no baja de
    accept_tol sigue probando semillas nuevas hasta max_restarts. Esto importa
    porque _solve_from_seed() no respeta los limites durante las iteraciones
    (a proposito, para no quedar atascado contra una cota), asi que puede
    converger a una rama que luego el recorte arruina: p.ej. una solucion de
    codo espejado que necesita joint_5 = 145 grados, fuera del limite de
    144.95. Esas soluciones se descartan y se sigue buscando, en vez de
    devolverlas como "la mejor" y reportar fallo.

    Determinismo: con rng=None se usa una semilla FIJA, asi que la misma
    llamada devuelve siempre la misma solucion. Antes se usaba entropia del
    sistema y el mismo punto podia resolverse con la muneca volteada en cada
    corrida, o fallar de forma intermitente (~1% de las veces). Para obtener
    el comportamiento aleatorio anterior, pasar rng=np.random.default_rng().

    p_target: (3,) posicion deseada del TCP en frame base [m]
    R_target: (3,3) orientacion deseada del TCP en frame base, o None para
        dejar la orientacion libre (solo se resuelve la posicion; el solver
        usa la orientacion que le resulte mas natural/alcanzable, dando
        mayor alcance util).
    q0: semilla inicial opcional (p.ej. la solucion del punto anterior, para
        warm-start en movimientos secuenciales). Se prueba primero.
    n_restarts: semillas a probar antes de considerar que el punto es dificil
        (se siguen probando igual hasta max_restarts si no hay solucion).
    max_restarts: tope duro de semillas. Solo se llega aca si el punto
        realmente no es alcanzable.
    accept_tol: error (tras recortar a limites) con el que se acepta una
        solucion y se deja de buscar.

    Devuelve (q, ok, error_final) con q en radianes, ya recortado a limites.
    """
    if rng is None:
        # semilla fija: misma entrada -> misma solucion, en toda corrida
        rng = np.random.default_rng(0)

    best_q, best_err = None, np.inf
    best_err_libre = np.inf   # mejor error SIN recortar a limites
    intentos = 0
    presupuesto = max(n_restarts, max_restarts)

    while intentos < presupuesto:
        if intentos == 0 and q0 is not None:
            seed = np.array(q0, dtype=float)
        else:
            seed = np.array([rng.uniform(lo, hi) for lo, hi in JOINT_LIMITS])
        intentos += 1

        q, err_libre = _solve_from_seed(seed, p_target, R_target,
                                        max_iters, tol)
        q_clamped = _clamp(q)
        err_clamped = np.linalg.norm(_pose_error(q_clamped, p_target, R_target))
        best_err_libre = min(best_err_libre, err_libre)
        if err_clamped < best_err:
            best_q, best_err = q_clamped.copy(), err_clamped
        if best_err < accept_tol:
            break
        if intentos >= n_restarts and best_err_libre > accept_tol:
            # Ni ignorando los limites articulares se llega al punto: no hay
            # solucion y seguir sorteando semillas es tiempo perdido. Solo se
            # insiste hasta max_restarts cuando el solver SI converge libre y
            # lo que falla es el recorte a limites (rama mala).
            break

    return best_q, best_err < 1e-3, best_err


def rpy_to_matrix(roll, pitch, yaw):
    """Matriz de rotacion R = Rz(yaw) * Ry(pitch) * Rx(roll), angulos en radianes."""
    cr, sr = np.cos(roll), np.sin(roll)
    cp, sp = np.cos(pitch), np.sin(pitch)
    cy, sy = np.cos(yaw), np.sin(yaw)
    Rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
    Ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
    Rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


# Orientaciones preestablecidas, por comodidad:
# gripper apuntando derecho hacia abajo (eje z de la herramienta = -z global)
R_GRIPPER_DOWN = np.array([
    [1.0, 0.0,  0.0],
    [0.0, -1.0, 0.0],
    [0.0, 0.0, -1.0],
])
# identidad (tal como sale el TCP en home, q=0): util para probar alcance libre
R_IDENTITY = np.eye(3)

# Orientacion para tomar una bebida de la mesa. NO es un valor elegido a mano:
# se midio leyendo /joint_states con el brazo ya colocado en la pose buena y
# aplicandole la cinematica directa. Propiedades:
#   eje de aproximacion  [0.854, 0.131, -0.504]
#   inclinacion          59.7 grados respecto de la vertical
#   azimut               8.7 grados (se inclina casi recto hacia adelante, +x)
# Posicion donde se midio: (0.3667, -0.0006, 0.0599). El margen articular en
# esa configuracion es de 7 grados, asi que es una pose util pero ajustada.
R_PICK_DRINK = rpy_to_matrix(np.radians(-177.64),
                             np.radians(59.71),
                             np.radians(-168.57))
