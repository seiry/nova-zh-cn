"""inboxes.py A.ppm B.ppm x0,y0,x1,y1 ...: exit 0 when every pixel that differs between the two 720x480 frames lies
inside one of the boxes (inclusive)."""
import sys
a, b = (open(p, 'rb').read()[-720 * 480 * 3:] for p in sys.argv[1:3])
boxes = [tuple(map(int, s.split(','))) for s in sys.argv[3:]]
for i in range(0, len(a), 3):
    if a[i:i + 3] != b[i:i + 3]:
        x, y = i // 3 % 720, i // 3 // 720
        if not any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in boxes): sys.exit(1)
