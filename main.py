from machine import Pin, SPI, I2C, ADC, PWM, freq
from st7796 import ST7796
import framebuf
import micropython
import array
import gc
import time
import math

# Overclock estavel do RP2350 (Pico 2 W) para 300 MHz
freq(300_000_000)

# Mantem LED1 RGB (GP12) apagado na EP-0172
Pin(12, Pin.OUT, value=0)
led_d1 = Pin(16, Pin.OUT, value=0)
led_d2 = Pin(17, Pin.OUT, value=0)

buzzer = PWM(Pin(13))
buzzer.duty_u16(0)

def bip(f=1800, ms=18):
    buzzer.freq(f)
    buzzer.duty_u16(14000)
    time.sleep_ms(ms)
    buzzer.duty_u16(0)

# Display ST7796S em SPI0 a 75 MHz
spi = SPI(0, baudrate=75_000_000, polarity=0, phase=0, sck=Pin(2), mosi=Pin(3), miso=Pin(4))
tft = ST7796(spi, cs=Pin(5), dc=Pin(6), rst=Pin(7))

# Touch Capacitivo GT911 (I2C0: GP8/GP9, TPRST=GP10, TPINT=GP11)
tp_rst = Pin(10, Pin.OUT, value=0)
tp_int = Pin(11, Pin.OUT, value=0)
time.sleep_ms(50)
tp_rst(1)
time.sleep_ms(10)
tp_int.init(Pin.IN)
time.sleep_ms(100)

i2c = I2C(0, sda=Pin(8), scl=Pin(9), freq=400_000)
devs = i2c.scan()
GT911_ADDR = 0x5D if 0x5D in devs else (0x14 if 0x14 in devs else None)

joy_x = ADC(Pin(26))
joy_y = ADC(Pin(27))
joy_sw = Pin(22, Pin.IN, Pin.PULL_UP)
btn1 = Pin(15, Pin.IN, Pin.PULL_UP)  # Alterna Shader (Phong / Hibrido / Raio-X)
btn2 = Pin(14, Pin.IN, Pin.PULL_UP)  # Troca figura 3D complexa

# Framebuffer 160x240 em RGB565 (76.8 KB)
W, H = 160, 240
buf = bytearray(W * H * 2)
fb = framebuf.FrameBuffer(buf, W, H, framebuf.RGB565)
linha_320 = bytearray(320 * 2)

@micropython.viper
def limpar_gradiente_viper(b: ptr32):
    idx: int = 0
    for y in range(240):
        b_val: int = 2 if y < 130 else ((y - 130) >> 3)
        if b_val > 14:
            b_val = 14
        r_val: int = b_val >> 2
        c16: int = (r_val << 11) | b_val
        swapped: int = ((c16 & 0xFF) << 8) | (c16 >> 8)
        c32: int = swapped | (swapped << 16)
        for _ in range(80):
            b[idx] = c32
            idx += 1

@micropython.viper
def preencher_triangulo_viper(b: ptr16, x0: int, y0: int, x1: int, y1: int, x2: int, y2: int, cor: int):
    # Ordena os vertices por Y crescente (y0 <= y1 <= y2)
    t: int = 0
    if y0 > y1:
        t = y0; y0 = y1; y1 = t
        t = x0; x0 = x1; x1 = t
    if y1 > y2:
        t = y1; y1 = y2; y2 = t
        t = x1; x1 = x2; x2 = t
    if y0 > y1:
        t = y0; y0 = y1; y1 = t
        t = x0; x0 = x1; x1 = t

    if y2 == y0 or y2 < 0 or y0 >= 240:
        return

    total_h: int = y2 - y0
    y: int = y0
    if y < 0:
        y = 0
    y_end: int = y2
    if y_end > 239:
        y_end = 239

    while y <= y_end:
        xa: int = x0 + ((x2 - x0) * (y - y0)) // total_h
        xb: int = 0
        if y < y1:
            seg_h: int = y1 - y0
            if seg_h > 0:
                xb = x0 + ((x1 - x0) * (y - y0)) // seg_h
            else:
                xb = x0
        else:
            seg_h2: int = y2 - y1
            if seg_h2 > 0:
                xb = x1 + ((x2 - x1) * (y - y1)) // seg_h2
            else:
                xb = x1

        if xa > xb:
            t = xa; xa = xb; xb = t

        if xa < 0:
            xa = 0
        if xb > 159:
            xb = 159

        row: int = y * 160
        x: int = xa
        while x <= xb:
            b[row + x] = cor
            x += 1
        y += 1

@micropython.viper
def expandir_linha_2x(src: ptr16, dst: ptr16, offset: int):
    s_idx: int = offset
    d_idx: int = 0
    for _ in range(160):
        px: int = src[s_idx]
        dst[d_idx] = px
        dst[d_idx + 1] = px
        s_idx += 1
        d_idx += 2

def enviar_tela_2x():
    tft.set_window(0, 0, 319, 479)
    tft.dc(1)
    tft.cs(0)
    for y in range(240):
        expandir_linha_2x(buf, linha_320, y * 160)
        spi.write(linha_320)
        spi.write(linha_320)
    tft.cs(1)

def rgb565_swapped(r, g, b):
    if r > 255: r = 255
    if g > 255: g = 255
    if b > 255: b = 255
    c = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
    return ((c & 0xFF) << 8) | (c >> 8)

# --- GERADORES DE MALHAS 3D ---

def empacotar_malha(verts_list, faces_list):
    nv = len(verts_list)
    nf = len(faces_list)
    vx = array.array('f', [v[0] for v in verts_list])
    vy = array.array('f', [v[1] for v in verts_list])
    vz = array.array('f', [v[2] for v in verts_list])
    f_data = array.array('H', [0] * (nf * 6))
    for k, (i0, i1, i2, (cr, cg, cb)) in enumerate(faces_list):
        base = k * 6
        f_data[base] = i0
        f_data[base + 1] = i1
        f_data[base + 2] = i2
        f_data[base + 3] = cr
        f_data[base + 4] = cg
        f_data[base + 5] = cb
    return nv, vx, vy, vz, nf, f_data

def criar_trefoil_knot(seg_u=30, seg_v=8, raio_tubo=0.34):
    verts, faces, centros = [], [], []
    for i in range(seg_u):
        t = (i / seg_u) * 2.0 * math.pi
        centros.append((
            (math.sin(t) + 2.0 * math.sin(2.0 * t)) * 0.52,
            (math.cos(t) - 2.0 * math.cos(2.0 * t)) * 0.52,
            (-math.sin(3.0 * t)) * 0.52
        ))
    for i in range(seg_u):
        p_prev = centros[(i - 1) % seg_u]
        p_curr = centros[i]
        p_next = centros[(i + 1) % seg_u]
        tx, ty, tz = p_next[0] - p_prev[0], p_next[1] - p_prev[1], p_next[2] - p_prev[2]
        tl = math.sqrt(tx*tx + ty*ty + tz*tz) + 1e-6
        tx, ty, tz = tx/tl, ty/tl, tz/tl
        nx, ny, nz = -ty, tx, 0.0
        nl = math.sqrt(nx*nx + ny*ny + nz*nz) + 1e-6
        nx, ny, nz = nx/nl, ny/nl, nz/nl
        bx, by, bz = ty * nz - tz * ny, tz * nx - tx * nz, tx * ny - ty * nx
        for j in range(seg_v):
            a = (j / seg_v) * 2.0 * math.pi
            ca, sa = math.cos(a), math.sin(a)
            verts.append((
                p_curr[0] + raio_tubo * (ca * nx + sa * bx),
                p_curr[1] + raio_tubo * (ca * ny + sa * by),
                p_curr[2] + raio_tubo * (ca * nz + sa * bz)
            ))
    for i in range(seg_u):
        ni = (i + 1) % seg_u
        hue = (i / seg_u) * 6.283
        cor = (
            int(145 + 110 * math.sin(hue)),
            int(145 + 110 * math.sin(hue + 2.09)),
            int(145 + 110 * math.sin(hue + 4.18))
        )
        for j in range(seg_v):
            nj = (j + 1) % seg_v
            p0, p1 = i * seg_v + j, ni * seg_v + j
            p2, p3 = ni * seg_v + nj, i * seg_v + nj
            # Winding order corrigido para fora
            faces.append((p0, p2, p1, cor))
            faces.append((p0, p3, p2, cor))
    return empacotar_malha(verts, faces)

def criar_estrela_icosaedrica(raio_base=0.95, raio_ponta=1.95):
    phi = (1.0 + math.sqrt(5.0)) / 2.0
    ico_v = [
        (-1,  phi, 0), ( 1,  phi, 0), (-1, -phi, 0), ( 1, -phi, 0),
        ( 0, -1,  phi), ( 0,  1,  phi), ( 0, -1, -phi), ( 0,  1, -phi),
        ( phi, 0, -1), ( phi, 0,  1), (-phi, 0, -1), (-phi, 0,  1)
    ]
    norm = math.sqrt(1.0 + phi * phi)
    verts = [(x / norm * raio_base, y / norm * raio_base, z / norm * raio_base) for x, y, z in ico_v]
    ico_f = [
        (0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11),
        (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
        (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9),
        (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)
    ]
    faces = []
    for idx, (a, b, c) in enumerate(ico_f):
        va, vb, vc = verts[a], verts[b], verts[c]
        cx = (va[0] + vb[0] + vc[0]) / 3.0
        cy = (va[1] + vb[1] + vc[1]) / 3.0
        cz = (va[2] + vb[2] + vc[2]) / 3.0
        cl = math.sqrt(cx*cx + cy*cy + cz*cz) + 1e-6
        p_idx = len(verts)
        verts.append((cx / cl * raio_ponta, cy / cl * raio_ponta, cz / cl * raio_ponta))
        cor = (255, 185, 30) if idx % 2 == 0 else (255, 65, 90)
        faces.append((a, b, p_idx, cor))
        faces.append((b, c, p_idx, cor))
        faces.append((c, a, p_idx, cor))
    return empacotar_malha(verts, faces)

def criar_torus_espiral(R=1.28, r=0.46, seg_u=20, seg_v=10):
    verts, faces = [], []
    for i in range(seg_u):
        u = (i / seg_u) * 2.0 * math.pi
        cu, su = math.cos(u), math.sin(u)
        for j in range(seg_v):
            v = (j / seg_v) * 2.0 * math.pi
            rv = r * (1.0 + 0.22 * math.sin(3.0 * u + 4.0 * v))
            cv, sv = math.cos(v), math.sin(v)
            verts.append(((R + rv * cv) * cu, (R + rv * cv) * su, rv * sv))
    for i in range(seg_u):
        ni = (i + 1) % seg_u
        for j in range(seg_v):
            nj = (j + 1) % seg_v
            p0, p1 = i * seg_v + j, ni * seg_v + j
            p2, p3 = ni * seg_v + nj, i * seg_v + nj
            cor = (0, 235, 210) if ((i + j) % 2 == 0) else (45, 120, 255)
            faces.append((p0, p1, p2, cor))
            faces.append((p0, p2, p3, cor))
    return empacotar_malha(verts, faces)

def criar_capsula_orbital():
    verts, faces = [], []
    seg = 14
    aneis = [
        (-1.45, 0.01, (255, 110, 30)),
        (-1.25, 0.68, (255, 110, 30)),
        (-1.12, 0.72, (210, 220, 235)),
        ( 0.25, 0.44, (235, 240, 250)),
        ( 0.30, 0.48, (70, 140, 220)),
        ( 1.05, 0.48, (60, 120, 200)),
        ( 1.38, 0.24, (90, 95, 110)),
    ]
    for y_pos, raio, _ in aneis:
        for k in range(seg):
            a = (k / seg) * 2.0 * math.pi
            verts.append((raio * math.cos(a), y_pos, raio * math.sin(a)))
    for r_idx in range(len(aneis) - 1):
        cor = aneis[r_idx + 1][2]
        b1, b2 = r_idx * seg, (r_idx + 1) * seg
        for k in range(seg):
            nk = (k + 1) % seg
            # Winding order corrigido para fora
            faces.append((b1 + k, b2 + nk, b1 + nk, cor))
            faces.append((b1 + k, b2 + k, b2 + nk, cor))
    for lado in (-1.0, 1.0):
        base = len(verts)
        x0, x1 = lado * 0.48, lado * 1.95
        verts.extend([
            (x0, 0.55, -0.24), (x1, 0.55, -0.24), (x1, 0.55, 0.24), (x0, 0.55, 0.24),
            (x0, 0.51, -0.24), (x1, 0.51, -0.24), (x1, 0.51, 0.24), (x0, 0.51, 0.24),
        ])
        faces.extend([
            (base, base+2, base+1, (20, 170, 255)), (base, base+3, base+2, (20, 170, 255)),
            (base+4, base+5, base+6, (15, 90, 180)), (base+4, base+6, base+7, (15, 90, 180)),
        ])
    return empacotar_malha(verts, faces)

fabricas_modelos = [
    ("TREFOIL KNOT", criar_trefoil_knot),
    ("ESTRELA 20P", criar_estrela_icosaedrica),
    ("TORUS ESPIRAL", criar_torus_espiral),
    ("CAPSULA ORBITAL", criar_capsula_orbital),
]

modos_nome = ["PHONG METAL", "HIBRIDO CAD", "RAIO-X 3D"]

MAX_V = 300
MAX_F = 520
rx = array.array('f', [0.0] * MAX_V)
ry = array.array('f', [0.0] * MAX_V)
rz = array.array('f', [0.0] * MAX_V)
px = array.array('h', [0] * MAX_V)
py = array.array('h', [0] * MAX_V)

vis_z = array.array('f', [0.0] * MAX_F)
vis_idx = array.array('H', [0] * MAX_F)
vis_cor = array.array('H', [0] * MAX_F)

def carregar_modelo(idx):
    gc.collect()
    nome, fn = fabricas_modelos[idx]
    dados = fn()
    gc.collect()
    return nome, dados

modelo_idx = 0
nome_modelo, (nv, vx_arr, vy_arr, vz_arr, nf, f_data) = carregar_modelo(modelo_idx)

shader_idx = 0
zoom_3d = 132.0
ax, ay, az = 0.45, 0.25, 0.0
vx_rot, vy_rot, vz_rot = 0.032, 0.042, 0.012

ultimo_toque = None
cor_hud = rgb565_swapped(180, 240, 255)
cor_grid = rgb565_swapped(35, 65, 110)
cor_borda_cad = rgb565_swapped(255, 220, 90)

t_prev = time.ticks_ms()
fps_atual = 0
quadros = 0

def desenhar_grade_chao(cy_rot, sy_rot, zoom):
    y_chao = -1.85
    dist = 4.6
    for i in range(-3, 4):
        x_w = i * 0.65
        rx1 = x_w * cy_rot - 2.2 * sy_rot
        rz1 = -x_w * sy_rot - 2.2 * cy_rot
        rx2 = x_w * cy_rot + 2.2 * sy_rot
        rz2 = -x_w * sy_rot + 2.2 * cy_rot
        f1 = zoom / (dist - rz1)
        f2 = zoom / (dist - rz2)
        fb.line(int(80 + rx1 * f1), int(120 - y_chao * f1),
                int(80 + rx2 * f2), int(120 - y_chao * f2), cor_grid)

        rx3 = -1.95 * cy_rot + x_w * sy_rot
        rz3 = 1.95 * sy_rot + x_w * cy_rot
        rx4 = 1.95 * cy_rot + x_w * sy_rot
        rz4 = -1.95 * sy_rot + x_w * cy_rot
        f3 = zoom / (dist - rz3)
        f4 = zoom / (dist - rz4)
        fb.line(int(80 + rx3 * f3), int(120 - y_chao * f3),
                int(80 + rx4 * f4), int(120 - y_chao * f4), cor_grid)

while True:
    t_now = time.ticks_ms()
    dt = time.ticks_diff(t_now, t_prev)
    if dt > 0:
        fps_atual = int(1000 / dt)
    t_prev = t_now

    limpar_gradiente_viper(buf)

    # Touch GT911
    if GT911_ADDR:
        status = i2c.readfrom_mem(GT911_ADDR, 0x814E, 1, addrsize=16)[0]
        if status & 0x80:
            if (status & 0x0F) > 0:
                dados = i2c.readfrom_mem(GT911_ADDR, 0x8150, 4, addrsize=16)
                tx = dados[0] | (dados[1] << 8)
                ty = dados[2] | (dados[3] << 8)
                if ultimo_toque is not None:
                    vy_rot = (tx - ultimo_toque[0]) * 0.012
                    vx_rot = -(ty - ultimo_toque[1]) * 0.012
                ultimo_toque = (tx, ty)
            else:
                ultimo_toque = None
            i2c.writeto_mem(GT911_ADDR, 0x814E, b'\x00', addrsize=16)

    # Joystick e Botoes
    jx = (joy_y.read_u16() - 32768) / 32768.0
    jy = (joy_x.read_u16() - 32768) / 32768.0
    if abs(jx) > 0.12:
        vy_rot = jx * 0.14
    if abs(jy) > 0.12:
        vx_rot = -jy * 0.14

    if joy_sw.value() == 0:
        zoom_3d = 185.0 if zoom_3d < 155.0 else 132.0
        bip(1700, 20)
        time.sleep_ms(160)

    if btn1.value() == 0:
        shader_idx = (shader_idx + 1) % 3
        bip(1400, 25)
        time.sleep_ms(160)

    if btn2.value() == 0:
        modelo_idx = (modelo_idx + 1) % len(fabricas_modelos)
        nome_modelo = ""
        vx_arr = vy_arr = vz_arr = f_data = None
        nome_modelo, (nv, vx_arr, vy_arr, vz_arr, nf, f_data) = carregar_modelo(modelo_idx)
        bip(2000, 25)
        time.sleep_ms(160)

    ax += vx_rot
    ay += vy_rot
    az += vz_rot
    vx_rot *= 0.992
    vy_rot *= 0.992

    sx, cx = math.sin(ax), math.cos(ax)
    sy, cy = math.sin(ay), math.cos(ay)
    sz, cz = math.sin(az), math.cos(az)

    desenhar_grade_chao(cy, sy, zoom_3d)

    dist_cam = 4.6
    for i in range(nv):
        x = vx_arr[i]
        y = vy_arr[i]
        z = vz_arr[i]

        y1 = y * cx - z * sx
        z1 = y * sx + z * cx
        x2 = x * cy + z1 * sy
        z2 = -x * sy + z1 * cy
        x3 = x2 * cz - y1 * sz
        y3 = x2 * sz + y1 * cz

        rx[i] = x3
        ry[i] = y3
        rz[i] = z2
        fator = zoom_3d / (dist_cam - z2)
        px[i] = int(80 + x3 * fator)
        py[i] = int(120 - y3 * fator)

    if shader_idx in (0, 1):
        n_vis = 0
        lx, ly, lz = 0.37, 0.56, 0.74

        for k in range(nf):
            base = k * 6
            i0 = f_data[base]
            i1 = f_data[base + 1]
            i2 = f_data[base + 2]

            v0x, v0y, v0z = rx[i0], ry[i0], rz[i0]
            ux, uy, uz = rx[i1] - v0x, ry[i1] - v0y, rz[i1] - v0z
            vx_e, vy_e, vz_e = rx[i2] - v0x, ry[i2] - v0y, rz[i2] - v0z

            nx = uy * vz_e - uz * vy_e
            ny = uz * vx_e - ux * vz_e
            nz = ux * vy_e - uy * vx_e

            if nz > 0.0:
                inv_n = 1.0 / (math.sqrt(nx * nx + ny * ny + nz * nz) + 1e-5)
                nx *= inv_n
                ny *= inv_n
                nz *= inv_n

                ndotl = nx * lx + ny * ly + nz * lz
                difusa = ndotl if ndotl > 0.0 else 0.0
                rz_ref = 2.0 * ndotl * nz - lz
                spec = int((rz_ref ** 10) * 195.0) if rz_ref > 0.0 else 0

                z_med = (v0z + rz[i1] + rz[i2]) * 0.333
                fog = 0.85 + z_med * 0.22
                if fog < 0.45: fog = 0.45
                elif fog > 1.15: fog = 1.15

                luz = (0.18 + 0.82 * difusa) * fog
                vis_z[n_vis] = z_med
                vis_idx[n_vis] = base
                vis_cor[n_vis] = rgb565_swapped(
                    int(f_data[base + 3] * luz) + spec,
                    int(f_data[base + 4] * luz) + spec,
                    int(f_data[base + 5] * luz) + spec
                )
                n_vis += 1

        for i in range(1, n_vis):
            kz = vis_z[i]
            ki = vis_idx[i]
            kc = vis_cor[i]
            j = i - 1
            while j >= 0 and vis_z[j] > kz:
                vis_z[j + 1] = vis_z[j]
                vis_idx[j + 1] = vis_idx[j]
                vis_cor[j + 1] = vis_cor[j]
                j -= 1
            vis_z[j + 1] = kz
            vis_idx[j + 1] = ki
            vis_cor[j + 1] = kc

        for m in range(n_vis):
            base = vis_idx[m]
            i0 = f_data[base]
            i1 = f_data[base + 1]
            i2 = f_data[base + 2]
            x0, y0 = px[i0], py[i0]
            x1, y1 = px[i1], py[i1]
            x2, y2 = px[i2], py[i2]

            preencher_triangulo_viper(buf, x0, y0, x1, y1, x2, y2, vis_cor[m])

            if shader_idx == 1:
                fb.line(x0, y0, x1, y1, cor_borda_cad)
                fb.line(x1, y1, x2, y2, cor_borda_cad)
                fb.line(x2, y2, x0, y0, cor_borda_cad)
    else:
        for k in range(nf):
            base = k * 6
            i0 = f_data[base]
            i1 = f_data[base + 1]
            i2 = f_data[base + 2]
            z_avg = (rz[i0] + rz[i1] + rz[i2]) * 0.333
            brilho = int(145 + z_avg * 75)
            if brilho < 45: brilho = 45
            elif brilho > 255: brilho = 255
            cor_z = rgb565_swapped(0, brilho, int(brilho * 0.9))
            fb.line(px[i0], py[i0], px[i1], py[i1], cor_z)
            fb.line(px[i1], py[i1], px[i2], py[i2], cor_z)
            fb.line(px[i2], py[i2], px[i0], py[i0], cor_z)

    fb.text(nome_modelo, 4, 4, cor_hud)
    fb.text("{0} | {1}FPS".format(modos_nome[shader_idx], fps_atual), 4, 228, cor_hud)

    enviar_tela_2x()
    led_d1.value(not led_d1.value())

    quadros += 1
    if quadros >= 60:
        gc.collect()
        quadros = 0