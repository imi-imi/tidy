"""Real trackpad-like mouse input on a Mac (Quartz events): drag, scroll, hover moves."""
import sys, time
import Quartz as Q


def post(e):
    Q.CGEventPost(Q.kCGHIDEventTap, e)


def move(x, y, kind=Q.kCGEventMouseMoved, button=Q.kCGMouseButtonLeft):
    post(Q.CGEventCreateMouseEvent(None, kind, (x, y), button))


def drag(x1, y1, x2, y2, steps=30, hold=0.3):
    move(x1, y1)
    post(Q.CGEventCreateMouseEvent(None, Q.kCGEventLeftMouseDown, (x1, y1), Q.kCGMouseButtonLeft))
    time.sleep(hold)
    for i in range(1, steps + 1):
        x = x1 + (x2 - x1) * i / steps
        y = y1 + (y2 - y1) * i / steps
        move(x, y, Q.kCGEventLeftMouseDragged)
        time.sleep(0.02)
    time.sleep(hold)
    post(Q.CGEventCreateMouseEvent(None, Q.kCGEventLeftMouseUp, (x2, y2), Q.kCGMouseButtonLeft))


def scroll(x, y, dy, n=40):
    move(x, y)
    for _ in range(n):
        e = Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitPixel, 1, dy)
        post(e)
        time.sleep(0.01)


def hover(points, n=3):
    for _ in range(n):
        for x, y in points:
            move(x, y)
            time.sleep(0.03)


cmd, *a = sys.argv[1:]
a = [float(v) for v in a]
if cmd == "drag":
    drag(*a)
elif cmd == "scroll":
    scroll(a[0], a[1], int(a[2]), int(a[3]) if len(a) > 3 else 40)
elif cmd == "hover":
    hover(list(zip(a[0::2], a[1::2])))
