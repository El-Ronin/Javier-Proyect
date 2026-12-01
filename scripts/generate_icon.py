import math
import os
import struct
import zlib


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _encode_png_rgba(size: int, pixels: bytearray) -> bytes:
    raw = bytearray()
    stride = size * 4
    for y in range(size):
        raw.append(0)
        start = y * stride
        raw.extend(pixels[start : start + stride])

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def _blend(dst, src_r, src_g, src_b, src_a):
    if src_a <= 0.0:
        return dst
    sa = min(1.0, max(0.0, src_a))
    dr, dg, db, da = dst
    da_f = da / 255.0
    out_a = sa + da_f * (1.0 - sa)
    if out_a <= 1e-6:
        return (0, 0, 0, 0)
    out_r = (src_r * sa + dr * da_f * (1.0 - sa)) / out_a
    out_g = (src_g * sa + dg * da_f * (1.0 - sa)) / out_a
    out_b = (src_b * sa + db * da_f * (1.0 - sa)) / out_a
    return (
        int(round(out_r)),
        int(round(out_g)),
        int(round(out_b)),
        int(round(out_a * 255.0)),
    )


def _sdf_rounded_box(px: float, py: float, half: float, radius: float) -> float:
    qx = abs(px) - (half - radius)
    qy = abs(py) - (half - radius)
    dx = max(qx, 0.0)
    dy = max(qy, 0.0)
    return math.hypot(dx, dy) + min(max(qx, qy), 0.0) - radius


def _sdf_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    pax, pay = px - ax, py - ay
    bax, bay = bx - ax, by - ay
    denom = bax * bax + bay * bay
    t = 0.0 if denom == 0.0 else max(0.0, min(1.0, (pax * bax + pay * bay) / denom))
    return math.hypot(pax - bax * t, pay - bay * t)


def _render_icon(size: int) -> bytes:
    pixels = bytearray(size * size * 4)
    aa = 1.35 / size

    for y in range(size):
        ny = (y + 0.5) / size * 2.0 - 1.0
        for x in range(size):
            nx = (x + 0.5) / size * 2.0 - 1.0

            # Outer rounded square badge
            d_box = _sdf_rounded_box(nx, ny, half=0.90, radius=0.34)
            col = (0, 0, 0, 0)

            if d_box < aa:
                alpha_box = min(1.0, max(0.0, (aa - d_box) / (2.0 * aa)))
                # Subtle dark radial gradient (#161b26 center -> #0d1117 edges)
                rad = min(1.0, math.hypot(nx, ny))
                bg_r = 22 * (1.0 - rad) + 13 * rad
                bg_g = 27 * (1.0 - rad) + 17 * rad
                bg_b = 38 * (1.0 - rad) + 23 * rad
                col = _blend(col, bg_r, bg_g, bg_b, alpha_box)

                # Glowing #58a6ff border ring
                ring_dist = abs(d_box + 0.055) - 0.032
                if ring_dist < aa:
                    a_ring = min(1.0, max(0.0, (aa - ring_dist) / (2.0 * aa))) * alpha_box
                    col = _blend(col, 88, 166, 255, a_ring * 0.95)

            # Inner orbital accent arc
            r_orb = math.hypot(nx, ny)
            d_orb = abs(r_orb - 0.62) - 0.022
            if d_orb < aa:
                a_orb = min(1.0, max(0.0, (aa - d_orb) / (2.0 * aa)))
                col = _blend(col, 88, 166, 255, a_orb * 0.25)

            # Stylized geometric "J" emblem in #a5d6ff / #58a6ff
            # Top bar + vertical stem + bottom curved hook
            d_top = _sdf_segment(nx, ny, -0.10, -0.40, 0.24, -0.40) - 0.095
            d_stem = _sdf_segment(nx, ny, 0.14, -0.40, 0.14, 0.16) - 0.095
            # Bottom hook arc centered at (-0.06, 0.16), radius 0.20, angles 0..pi
            cx, cy, r_hook = -0.06, 0.16, 0.20
            ang = math.atan2(ny - cy, nx - cx)
            if 0.0 <= ang <= math.pi * 0.92:
                d_hook = abs(math.hypot(nx - cx, ny - cy) - r_hook) - 0.095
            else:
                d_hook = min(
                    math.hypot(nx - (cx + r_hook), ny - cy) - 0.095,
                    math.hypot(nx - (cx + r_hook * math.cos(math.pi * 0.92)), ny - (cy + r_hook * math.sin(math.pi * 0.92))) - 0.095,
                )

            d_j = min(d_top, d_stem, d_hook)
            if d_j < aa * 3.5:
                # Soft cyan glow
                glow = max(0.0, 1.0 - max(0.0, d_j) / (aa * 3.5))
                col = _blend(col, 88, 166, 255, glow * 0.30)
            if d_j < aa:
                a_j = min(1.0, max(0.0, (aa - d_j) / (2.0 * aa)))
                t_grad = min(1.0, max(0.0, (ny + 0.5) / 1.0))
                jr = 165 * (1.0 - t_grad) + 88 * t_grad
                jg = 214 * (1.0 - t_grad) + 166 * t_grad
                jb = 255
                col = _blend(col, jr, jg, jb, a_j)

            # Small core dot on the left of top bar
            d_dot = math.hypot(nx + 0.27, ny + 0.40) - 0.075
            if d_dot < aa:
                a_dot = min(1.0, max(0.0, (aa - d_dot) / (2.0 * aa)))
                col = _blend(col, 63, 185, 80, a_dot)

            idx = (y * size + x) * 4
            pixels[idx] = col[0]
            pixels[idx + 1] = col[1]
            pixels[idx + 2] = col[2]
            pixels[idx + 3] = col[3]

    return _encode_png_rgba(size, pixels)


def build_ico(output_path: str) -> str:
    sizes = [16, 32, 48, 256]
    png_frames = [(s, _render_icon(s)) for s in sizes]

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    header = struct.pack("<HHH", 0, 1, len(png_frames))
    entries = bytearray()
    offset = 6 + 16 * len(png_frames)

    for s, payload in png_frames:
        dim = 0 if s >= 256 else s
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                dim,
                dim,
                0,
                0,
                1,
                32,
                len(payload),
                offset,
            )
        )
        offset += len(payload)

    with open(output_path, "wb") as f:
        f.write(header)
        f.write(entries)
        for _, payload in png_frames:
            f.write(payload)

    return output_path


if __name__ == "__main__":
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    target = os.path.join(repo_root, "assets", "javier.ico")
    build_ico(target)
    print(f"[OK] Icono generado en: {target}")
