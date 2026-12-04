import sys, numpy as np, cv2
from PIL import Image
src = np.array(Image.open(sys.argv[1]).convert('RGB'))
# Logo tile measured at 50% luminance: x 8.0..198.2, y 11.3..194.8, corner radius ~44 px
L, R, T, B, RAD = 8.0, 198.2, 11.3, 194.8, 44.0
cx, cy = (L + R) / 2, (T + B) / 2
S = 191                                    # square side = logo width; logo pixels are copied 1:1
x0, y0 = int(round(cx - S / 2)), int(round(cy - S / 2))
canvas = src[y0:y0 + S, x0:x0 + S].copy()
yy, xx = np.mgrid[0:S, 0:S].astype(float)
X, Y = xx + x0 + .5, yy + y0 + .5
inset = 2.5                                # stay clear of the anti-aliased white fringe
l, r, t, b, rad = L + inset, R - inset, T + inset, B - inset, RAD - inset
qx = np.maximum(np.maximum(l + rad - X, X - (r - rad)), 0)
qy = np.maximum(np.maximum(t + rad - Y, Y - (b - rad)), 0)
inside = (X >= l) & (X <= r) & (Y >= t) & (Y <= b) & (np.hypot(qx, qy) <= rad)
unknown = (~inside).astype(np.uint8) * 255
bgr = cv2.cvtColor(canvas, cv2.COLOR_RGB2BGR)
filled = cv2.cvtColor(cv2.inpaint(bgr, unknown, 8, cv2.INPAINT_TELEA), cv2.COLOR_BGR2RGB)
assert (filled[inside] == canvas[inside]).all()   # design pixels untouched
Image.fromarray(filled).save('master_small.png')
Image.fromarray(filled).resize((1024, 1024), Image.LANCZOS).convert('RGB').save('Icon-1024.png', optimize=True)
print('square', S, 'origin', x0, y0, 'filled px', int((unknown > 0).sum()), 'of', S * S)
