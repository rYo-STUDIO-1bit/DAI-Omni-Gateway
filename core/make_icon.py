#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate gateway.ico — 2nd Brain Data Gateway shortcut icon.

Brand: cyber-alchemical (brutalist + alchemy), gold on ink, NO cyan.
Glyph: alchemy hexagon enclosing a knowledge-graph node cluster.
Rendered big then downscaled (LANCZOS) so it stays crisp at 16px.
"""
import math
from PIL import Image, ImageDraw

S = 1024
INK = (14, 14, 16, 255)
GOLD = (212, 175, 55, 255)
GOLD_DIM = (150, 122, 38, 255)

img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# rounded-square ink plate
pad = int(S * 0.06)
d.rounded_rectangle([pad, pad, S - pad, S - pad], radius=int(S * 0.16), fill=INK,
                    outline=GOLD_DIM, width=int(S * 0.012))

# alchemy hexagon
cx = cy = S / 2
R = S * 0.34
hexv = [(cx + R * math.cos(math.radians(60 * i - 90)),
         cy + R * math.sin(math.radians(60 * i - 90))) for i in range(6)]
d.line(hexv + [hexv[0]], fill=GOLD, width=int(S * 0.018), joint="curve")

# knowledge-graph: central hub + ring nodes, edges first
hub = (cx, cy)
ring = [(cx + S * 0.20 * math.cos(math.radians(a)),
         cy + S * 0.20 * math.sin(math.radians(a)))
        for a in (-90, -18, 54, 126, 198)]
for p in ring:
    d.line([hub, p], fill=GOLD_DIM, width=int(S * 0.012))
# a couple cross-links for a "graph" feel
d.line([ring[0], ring[2]], fill=GOLD_DIM, width=int(S * 0.010))
d.line([ring[1], ring[4]], fill=GOLD_DIM, width=int(S * 0.010))

def dot(p, r, fill):
    d.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=fill)

for p in ring:
    dot(p, S * 0.035, GOLD)
dot(hub, S * 0.055, GOLD)
dot(hub, S * 0.028, INK)  # hollow hub center

sizes = [256, 128, 64, 48, 32, 16]
frames = [img.resize((n, n), Image.LANCZOS) for n in sizes]
out = "gateway.ico"
frames[0].save(out, format="ICO", sizes=[(n, n) for n in sizes],
               append_images=frames[1:])
print("wrote", out, sizes)
