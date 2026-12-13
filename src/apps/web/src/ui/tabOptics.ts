/** Normalized glass displacement: central area stays clear, curved rim
 * samples a few pixels toward the centre. Red/green encode X/Y for the
 * sRGB SVG filter. Generated once per geometry, never in the animation. */
export function refractionMap(width: number, height: number) {
  const canvas = document.createElement("canvas");
  canvas.width = Math.ceil(width * 2);
  canvas.height = height * 2;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const pixels = ctx.createImageData(canvas.width, canvas.height);
  const r = height / 2;
  const cap = width / 2 - r;
  for (let y = 0, i = 0; y < canvas.height; y++) {
    for (let x = 0; x < canvas.width; x++, i += 4) {
      const u = ((x + .5) / canvas.width - .5) * width;
      const dx = u - Math.max(-cap, Math.min(cap, u));
      const dy = (y + .5) / 2 - r;
      const distance = Math.hypot(dx, dy);
      const rim = Math.max(0, Math.min(1, (distance - r + 10) / 10));
      // A rounded bevel with a maximum displacement just inside the edge.
      const bend = 127 * rim * rim * (3 - 2 * rim) / (distance || 1);
      pixels.data[i] = 127.5 - dx * bend;
      pixels.data[i + 1] = 127.5 - dy * bend;
      pixels.data[i + 3] = 255;
    }
  }
  ctx.putImageData(pixels, 0, 0);
  return canvas.toDataURL();
}

/** Cut the moving capsule out of the neutral ink. Its coloured counterpart
 * is clipped by the actual lens. This avoids a second outline under refraction. */
export function lensCutout(pitch: number, height: number, x: number, sx: number, sy: number) {
  const cx = (x + .5) * pitch;
  const cy = height / 2;
  const cap = (pitch + 8 - height) * sx / 2;
  const rx = cy * sx;
  const ry = cy * sy;
  return `path(evenodd, "M-16 -16 H${pitch * 4 + 16} V${height + 16} H-16 Z
    M${cx - cap} ${cy - ry} h${cap * 2} a${rx} ${ry} 0 0 1 0 ${ry * 2}
    h${-cap * 2} a${rx} ${ry} 0 0 1 0 ${-ry * 2} Z")`.replaceAll("\n", " ");
}
