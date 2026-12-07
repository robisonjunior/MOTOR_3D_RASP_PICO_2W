# 🧊 ENGINE_3D_RASP_PICO_2W

### Motor Gráfico 3D em Tempo Real com Iluminação Phong Specular para Raspberry Pi Pico 2 W (RP2350) + GeeekPi EP-0172

*Pipeline completa de renderização 3D em MicroPython nativo (`@micropython.viper`) a 300 MHz: projeção em perspectiva, Backface Culling, ordenação Painter's Z-Sort in-place, sombreamento especular Phong, névoa de profundidade (Depth Fog) e interação via Touch Capacitivo GT911 e Joystick Analógico.*

---

## ✨ Visão Geral do Projeto

O **ENGINE_3D_RASP_PICO_2W** demonstra o potencial gráfico do microcontrolador **RP2350** (ARM Cortex-M33 Dual-Core com 520 KB de SRAM) acoplado à placa **GeeekPi Pico Breadboard Kit Plus (EP-0172)**, renderizando malhas poligonais complexas em tempo real sobre um display TFT de 3,5 polegadas (`ST7796S`) sem auxílio de GPU dedicada.

```text
                . - ~ ~ ~ - .
            . '   /   |   \   ' .        Pipeline 3D (RP2350 @ 300 MHz):
          /     /     |     \     \      1. Matriz Euler 3D (X, Y, Z)
         |-----*------*------*-----|     2. Backface Culling (Nz > 0)
         |    / \   /   \   / \    |     3. Phong Specular: (R·V)^10 + Depth Fog
          \  /   \ /     \ /   \  /      4. Painter's Z-Sort In-Place (0-alloc)
            ' .   *-------*   . '        5. Framebuffer 160x240 -> SPI 75 MHz (2x)
                ' - _ _ _ - '
```

---

## 🚀 Arquitetura da Pipeline Gráfica & Otimizações

Para evitar fragmentação da *heap* (`MemoryError`) e alcançar altas taxas de quadros em MicroPython puro com aceleração nativa, o motor foi estruturado em cinco estágios:

1. **Framebuffer Otimizado (`160 × 240` RGB565 → `320 × 480` Tela Cheia):**
   * O render ocorre em um buffer contínuo de **76,8 KB** na SRAM, preservando mais de **220 KB livres** para geometria e pilha do sistema.
   * Uma rotina em **`@micropython.viper`** expande cada linha `2×` horizontal e verticalmente em registradores de 16/32 bits e dispara via **SPI0 a 75 MHz**.
2. **Zero Alocação Dinâmica no Loop (`Zero-Alloc Pipeline`):**
   * Vértices transformados (`rx, ry, rz`), coordenadas projetadas (`px, py`) e listas de faces visíveis (`vis_z, vis_idx, vis_cor`) residem em buffers estáticos `array.array` pré-alocados.
   * As malhas são empacotadas em vetores planos de inteiros sem tuplas aninhadas, eliminando pausas do *Garbage Collector*.
3. **Iluminação Física Phong Specular + Depth Fog:**
   * Além da componente difusa ($\vec{N} \cdot \vec{L}$), calcula o vetor de reflexão especular ($R_z = 2(\vec{N} \cdot \vec{L})N_z - L_z$) elevado à potência 10 para gerar brilhos metálicos realistas nas superfícies curvas, combinados com atenuação atmosférica por profundidade ($Z$).
4. **Ordenação *Painter's Algorithm* (*Insertion Sort In-Place*):**
   * Como a coerência temporal entre quadros consecutivos mantém as faces quase ordenadas, o *Insertion Sort* ordena os polígonos do fundo para a frente em tempo próximo de $O(n)$ com **0 bytes** de memória auxiliar.
5. **Carregamento Sob Demanda (*Lazy Mesh Loading*):**
   * Apenas o modelo selecionado permanece instanciado na RAM; ao alternar figuras, a memória anterior é liberada antes de construir a próxima malha.

---

## 🔷 Modelos 3D Paramétricos Incluídos

| Modelo | Complexidade | Características Geométricas |
| :--- | :--- | :--- |
| **1. Trefoil Knot (Nó de Trevo)** | `240 vértices` / `480 triângulos` | Curva matemática 3D contínua de três lóbulos com gradiente espectral RGB ao longo da tangente. |
| **2. Estrela Icosaédrica (20 Pontas)** | `32 vértices` / `60 triângulos` | Poliedro estrelado baseado na razão áurea ($\phi$) com facetas alternadas de alto reflexo especular. |
| **3. Torus Espiralado (*Twisted Torus*)** | `200 vértices` / `400 triângulos` | Toroide de alta densidade com modulação senoidal helicoidal em relevo (`3u + 4v`). |
| **4. Cápsula Orbital** | `114 vértices` / `192 triângulos` | Módulo espacial multi-estágio com escudo térmico cônico, anel de acoplamento, bocal e painéis solares. |

---

## 🎨 Modos de Renderização (*Shaders* em Tempo Real)

* **`PHONG METAL`:** Superfície sólida preenchida com sombreamento difuso, reflexo especular branco brilhante e *Depth Fog* sem contornos artificiais.
* **`HIBRIDO CAD`:** Combina o preenchimento iluminado Phong com a sobreposição da malha poligonal (*wireframe* dourado), estilo visualização de engenharia CAD/CAM.
* **`RAIO-X 3D`:** Renderização transparente de arestas com intensidade luminosa proporcional à coordenada $Z$ (arestas frontais em ciano intenso, traseiras atenuadas).

---

## 🔌 Mapeamento de Hardware (GeeekPi EP-0172)

| Periférico | Barramento / Tipo | Pinos no Pico 2 W | Configuração no Firmware |
| :--- | :--- | :--- | :--- |
| **Display TFT 3,5" (ST7796S)** | SPI0 (`75 MHz`) | `GP2` (SCK), `GP3` (MOSI), `GP5` (CS), `GP6` (DC), `GP7` (RST) | Resolução `320 × 480` px (RGB565) |
| **Touch Capacitivo (GT911)** | I2C0 (`400 kHz`) | `GP8` (SDA), `GP9` (SCL), `GP10` (RST), `GP11` (INT) | Auto-detecção (`0x5D` / `0x14`) |
| **Joystick Analógico** | ADC / Digital | `GP26` (ADC0 - Eixo Y), `GP27` (ADC1 - Eixo X), `GP22` (SW) | Rotação Euler 3D + Toggle Zoom |
| **Botões Físicos** | Digital Input | `GP15` (`BTN1`), `GP14` (`BTN2`) | `Pin.PULL_UP` interno habilitado |
| **LEDs Indicadores** | Digital Output (3,3 V) | `GP16` (`D1`), `GP17` (`D2`) | `D1` alterna a cada quadro renderizado |
| **Buzzer Piezoelétrico** | PWM | `GP13` | Feedback sonoro tátil nos comandos |
| **LED1 RGB (WS2812B)** | Digital Output (`0 V`) | `GP12` (via jumper `R18 = 0 Ω`) | Travado em `0 V` no boot (ver nota) |

> **Nota Técnica — LED1 RGB (`GP12` / `R18`):**
> Na placa **EP-0172**, o LED WS2812B é alimentado em **5 V (`VBUS`)**, exigindo nível lógico alto mínimo de $3,5\text{ V}$ no pino `DIN`, enquanto as saídas GPIO do RP2350 operam em **3,3 V**. O firmware inicializa `Pin(12, Pin.OUT, value=0)` para evitar disparos espúrios durante o boot.

---

## 🎮 Guia de Controles Interativos

| Controle | Ação no Motor 3D | Feedback |
| :--- | :--- | :--- |
| **Arrastar Dedo na Tela (`GT911`)** | Aplica torque e velocidade angular nos eixos X e Y com inércia física | Rotação fluida direta |
| **Joystick (Eixos X/Y)** | Controla continuamente a velocidade e direção de giro 3D | Controle proporcional |
| **Clique no Joystick (`GP22`)** | Alterna nível de aproximação da câmera (**Zoom Normal** ↔ **Close-Up**) | Bip (`1700 Hz`) |
| **Botão `BTN1` (`GP15`)** | Alterna o modo de *shader* (**`PHONG METAL`** → **`HIBRIDO CAD`** → **`RAIO-X 3D`**) | Bip (`1400 Hz`) |
| **Botão `BTN2` (`GP14`)** | Carrega a próxima figura 3D complexa na memória | Bip (`2000 Hz`) |

---

## 📂 Estrutura do Repositório

```text
ENGINE_3D_RASP_PICO_2W/
├── main.py       # Motor 3D completo (RP2350 @ 300 MHz, Phong Shader, Viper e Touch GT911)
├── st7796.py     # Driver MicroPython para o controlador gráfico TFT ST7796S
└── README.md     # Documentação técnica e arquitetura da pipeline gráfica
```

---

## 🛠️ Instalação e Execução

1. Instale o firmware oficial do **MicroPython para Raspberry Pi Pico 2 W (RP2350)** na placa.
2. Copie os arquivos `st7796.py` e `main.py` para a raiz (`/`) da memória flash interna do Pico 2 W via **Thonny IDE**.
3. Reinicie a alimentação da placa: o motor 3D iniciará automaticamente exibindo o modelo ativo, o modo de renderização e o contador de **FPS** em tempo real na tela.

---

## 📚 Referências

* **Hardware Kit:** [52Pi Wiki — GeeekPi Pico Breadboard Kit Plus (EP-0172)](https://wiki.52pi.com/index.php?title=EP-0172)
* **SDK Oficial C/C++:** [geeekpi/pico_breakboard_kit](https://github.com/geeekpi/pico_breakboard_kit)
* **Datasheet RP2350:** [Raspberry Pi RP2350 Documentation](https://datasheets.raspberrypi.com/rp2350/rp2350-datasheet.pdf)

---

Desenvolvido por **Robison Egydio Lopes Junior** ([@robisonjunior](https://github.com/robisonjunior))